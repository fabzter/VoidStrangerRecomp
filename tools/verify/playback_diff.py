#!/usr/bin/env python3
"""Differential playback verifier — the core comparison stage of the regression gate.

Replays tools/verify/playback_suite.json against BOTH the donor original data.win
and a rebuilt data.win, then compares:

  1. room-transition sequence (exact ordered equality)                        — FAIL
  2. zero runtime errors in either run                                        — FAIL
  3. clean completion of the full frame budget in both runs                   — FAIL
  4. per-room frame counts (+-1 stdout-interleaving jitter tolerance)         — FAIL beyond +-1
  5. end-of-suite full-state frame dumps (method-ref + wall-clock normalized,
     cross-generation harness artifacts masked narrowly + enumerated)      — FAIL
  6. save-write-verify cycle: both runs must write a structurally valid
     save.vs (+ backups); orig-vs-rebuilt INI bytes compared with the volatile
     wall-clock playtime cell masked                                         — FAIL

This module reuses the proven comparison primitives of the milestone-0 harness
(tools/tests/test_compile_feasibility.py) by import — same normalization, same
donor sha256 preflight — and extends it with the save comparison.

Usage:
  python3 tools/verify/playback_diff.py --original DIR --rebuilt DIR --out DIR
          [--suite PATH]

Exit 0 = identical behavior (verdict PASS or PASS_WITH_MASKS), 1 = divergence,
2 = harness error. PASS_WITH_MASKS means behaviorally identical modulo
documented, enumerated cross-generation harness artifacts (result json
harness_masks) — distinguished from a clean PASS deliberately, never silently.
Writes <out>/playback-diff-result.json.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
import test_compile_feasibility as base  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SUITE = os.path.join(REPO, "tools/verify/playback_suite.json")
DEFAULT_PIXEL_FRAMES = os.path.join(REPO, "tools/verify/pixel_frames.json")
DEFAULT_CHAIN = os.path.join(REPO, "tools/verify/demoncourt_chain.json")

# Pixel-stage tolerance (phase 2, calibrated 2026-11-30): observed self-noise is
# EXACTLY ZERO (30/30 frames byte-identical across two back-to-back same-binary
# full-suite runs, 8.7M pixels compared). These bounds exist purely as insurance
# against host/driver nondeterminism never observed here — a genuine regression
# on the 4-shade grayscale palette shifts pixel populations by >=64 intensity
# steps, and even ONE corrupted 16x16 sprite at 3x scale is 0.79% of a frame —
# 79x the 0.01% bound. See tools/verify/pixel_frames.json.
PIXEL_MAX_CHANNEL_DELTA = 8
PIXEL_MAX_CHANGED_FRACTION = 0.0001

# Wall-clock volatile masking is FULLY STRUCTURAL as of 2026-11-30 (phase 1.5):
# every volatile cell is located by coordinate inside the ds_grid_write/ds_list_write
# wire format and zeroed in place, immune to mid-payload insertions AND to total
# payload-length drift. The previous hex-window design (start- and end-anchored
# offsets in VOLATILE_MASKS) was proven unsafe twice over by the extended suite
# (out/verify/20261130-104458): the playtime double at grid cell (2,0) moved 12
# bytes when equipment string cells inserted mid-payload, and the end-relative
# timestamp windows landed on whatever bytes the length shift left there — masking
# empty air in some shapes and CORRUPTING structural data (tags/lengths) in others,
# which then broke any downstream structural parse. Hex windows remain supported
# in mask_volatile for future genuinely-position-stable entries but the table is
# intentionally empty.
# Empirical basis for volatility: same-binary same-input control runs flip exactly
# these cells run-to-run while frame dumps compare identical (out/verify-probe/ctrl-v-*).
VOLATILE_MASKS = {
    # INTENTIONALLY EMPTY since 2026-11-30 (phase 1.5). Hex-position masking —
    # whether start- or end-anchored — was proven unsafe by construction: the
    # grid grows mid-payload as equipment/string cells insert (shifting every
    # byte after the insertion), and the backup rotation carries different-length
    # payloads (so even end-relative windows land on different bytes per file).
    # Worse, a misaligned end-relative window CORRUPTS structural data (tags/
    # length fields), breaking downstream structural parsing — the exact failure
    # in out/verify/20261130-104458: the playtime double at grid cell (2,0) sat
    # 12 bytes away from the pinned [180,196) window, which masked empty air.
    # All volatile cells are now masked structurally by wire-format coordinate —
    # see STRUCTURAL_VOLATILE below. The hex-window machinery in mask_volatile()
    # remains supported for any future entry that is genuinely position-stable.
}

# Structural volatile masking (2026-11-30): wall-clock volatile content pinned by
# CELL COORDINATE inside the ds_grid_write / ds_list_write wire format, immune to
# mid-payload insertions by construction. Keyed by INI key, then by parser kind:
#   "grid": {"Player Info": [(x, y), ...]}  — full value bytes of the cell (type tag
#                                           preserved, payload zeroed; length never
#                                           changes because these cells are f64/i32)
#   "list": {"Rcrds": [index, ...]}         — same per element
# Entries:
#   Player Info (2,0)  playtime fractional-seconds accumulator — obj_inventory_Step_0
#                      adds delta_time*0.0001 per frame: pure wall-clock, exact only
#                      if both sides run at identical real-world speed (they don't:
#                      parallel headless runners diverge by seconds over a long suite)
#   Player Info (2,1)  whole-seconds rollover of the same accumulator — co-varies
#                      exactly with (2,0)
#   Player Info (9,2)  load wall-clock timestamp double written by scr_loadgame
#                      (date_current_datetime at load)
#   Player Info (9,3)  save wall-clock timestamp double written by exit_game/
#                      scr_savegame — quantized to exactly 1/86400 = one second;
#                      parallel runs straddling a second boundary write values
#                      differing by exactly one quantum while frame dumps compare
#                      bit-identical (proven out/verify/20261128-014748)
#   Rcrds [1]          speedrun-timer frame integrator (same delta_time wall-clock
#                      class; 10 vs 11 across frame-identical control runs)
#   Rcrds [10],[11],[12]  wall-clock playtime seconds/minutes/hours integrators —
#                      obj_inventory_Step_0.gml lines 1-16: rcds_ms accumulates
#                      delta_time*0.0001 per frame and rolls into [10] every 100ms
#                      of REAL time, cascading into minutes [11] and hours [12].
#                      Same wall-clock class as (2,0)/(2,1) above: proven divergent
#                      18-vs-19 across frame-dump-identical parallel runs in the
#                      2026-11-30 ide_diff verification (out/ide-diff/20261130-120358),
#                      where the suite's real-world duration straddles a one-second
#                      rollover boundary.
STRUCTURAL_VOLATILE = {
    "Player Info": {"kind": "grid", "cells": [(2, 0), (2, 1), (9, 2), (9, 3)]},
    "Rcrds": {"kind": "list", "cells": [1, 10, 11, 12]},
}


# ----------------------------------------------------------------------
# Cross-generation harness-artifact masking (final-fixwave I1, 2026-11-28)
# ----------------------------------------------------------------------
# The frame-dump comparison runs against blobs of DIFFERENT GameMaker
# generations when the IDE-compile path is verified: the donor original is a
# pre-2024.14 blob, the igor-compiled artifact is a 2024.14.x blob. Two
# butterscotch behaviors make correct artifacts diverge on every run:
#
#   1. DEPTH — butterscotch src/runner.c ~line 1928: the room-layer depth
#      assignment (`inst->depth = layer->depth`) is gated on
#      `DataWin_isVersionOlder(dataWin, 2024, 14, 0, 0)`. On >=2024.14 blobs
#      the harness NEVER seeds layer depth, so every instance whose depth is
#      never written at runtime reads 0 in the frame dump regardless of the
#      layer depth recorded in the room data. The artifact's room/layer
#      depths themselves are proven byte-correct by the independent
#      same-reader UTMT decode comparison (compare_tilegrids.py), so these
#      cells are unmeasurable-by-this-harness, not evidence of a defect.
#      Mask shape (narrow): the depth cell diverges AND the >=2024.14 side
#      reads EXACTLY 0 AND the pre-2024.14 side reads nonzero. Masks never
#      activate same-generation (a same-gen depth divergence is a genuine
#      runtime-write bug), never when detection is indeterminate, and never
#      when the new-gen side is nonzero (a nonzero value means runtime wrote
#      depth — the divergence is then a genuine write difference).
#
#   2. obj_menu string_width-derived scroll cells — cross-generation FONT
#      measurement differs inside butterscotch even though the font artifact
#      is byte-exact donor-vs-compiled (proven independently by
#      compare_assetsummary: scalar metrics + full glyph table identical) and
#      the scroll fonts are zero-kerning. The pinned keys below are PROVABLY
#      derived from string_width() of a csv string:
#        tree/gml/gml_Object_obj_menu_Create_0.gml lines 24-25, 116-117
#        tree/gml/gml_Object_obj_menu_Step_0.gml lines 472-477, 505-511
#          ctrl_scroll_add  = string_width(ctrl_string)
#          ctrl_scroll_half = string_width(ctrl_string) * 0.5
#          ctrl_scroll_x    cycles within [-ctrl_scroll_add, 0]
#          add_scroll_add   = string_width(add_string)
#          add_scroll_half  = string_width(add_string) * 0.5
#          add_scroll_x     cycles within [-add_scroll_add, 0]
#      Mask shape (narrow): obj_menu selfVariables only, pinned keys only,
#      cross-generation only, and ONLY while the feeding string cell
#      (ctrl_string / add_string) compares EQUAL — a divergent string is a
#      genuine content divergence and fails. The scroll_x positions are
#      maskable only when their cycle length (_add cell) is itself masked;
#      an x divergence with equal cycle length is a genuine stepping bug.
#
# Masked cells are enumerable evidence: every mask carries instance, object,
# cell, both values and the justification, lands in result.harness_masks,
# and forces the PASS_WITH_MASKS verdict so the gate output always
# distinguishes "behaviorally identical" from "behaviorally identical modulo
# N documented harness artifacts". A masked count of zero on a cross-gen
# comparison means a clean PASS. Any divergence outside these cells fails
# the gate exactly as before.

# obj_menu selfVariables provably derived from string_width() — see above.
# key -> (feeding string cell, cycle-length cell or None).
# scroll_x cells mask only through their cycle-length cell.
SCROLL_WIDTH_CELLS = {
    "ctrl_scroll_add": ("ctrl_string", None),
    "ctrl_scroll_half": ("ctrl_string", None),
    "ctrl_scroll_x": ("ctrl_string", "ctrl_scroll_add"),
    "add_scroll_add": ("add_string", None),
    "add_scroll_half": ("add_string", None),
    "add_scroll_x": ("add_string", "add_scroll_add"),
}
SCROLL_WIDTH_OBJECT = "obj_menu"


def _iff_chunk_offsets(path):
    """(data, {fourcc: [(body_offset, length)]}) for an IFF FORM (GM data.win
    layout, same scan shape as compare_assetsummary.iff_chunk_lengths).
    Returns None when the file is not a FORM or unreadable."""
    import re as _re
    import struct as _st
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    if data[:4] != b"FORM":
        return None
    chunks = {}
    pos = 8
    n = len(data)
    while pos + 8 <= n:
        fourcc_bytes = data[pos:pos + 4]
        if not _re.match(rb"^[A-Z0-9]{4}$", fourcc_bytes):
            break
        fourcc = fourcc_bytes.decode("ascii")
        length = _st.unpack("<I", data[pos + 4:pos + 8])[0]
        if length > n:
            break
        chunks.setdefault(fourcc, []).append((pos + 8, length))
        pos += 8 + length
        if pos + 8 <= n and not _re.match(rb"^[A-Z0-9]{4}$", data[pos:pos + 4]):
            for skip in range(1, 9):
                cand = data[pos + skip:pos + skip + 4]
                if _re.match(rb"^[A-Z0-9]{4}$", cand or b""):
                    pos += skip
                    break
            else:
                break
    return data, chunks


def detect_gen202414(datawin_path):
    """Detect whether a data.win blob is in the >=2024.14 generation — the
    butterscotch depth gate boundary.

    Mirrors butterscotch src/data_win.c parseAGRP lines 725-755: GM 2024.14
    added a `path` string to each AudioGroup entry, so consecutive entry
    pointers in the AGRP chunk sit 8+ bytes apart (name+path string pointers)
    where pre-2024.14 entries sit 4 apart (name only). GEN8's own version
    fields are unreliable for GMS2 blobs (butterscotch comment: 'since GM:S 2
    the value in the GEN8 chunk is not accurate') — feature detection is the
    only truthful signal.

    Returns True (>=2024.14), False (pre-2024.14), or None (indeterminate:
    unreadable/not-FORM/no usable AGRP — the fail-closed outcome, masks stay
    inactive)."""
    import struct as _st
    parsed = _iff_chunk_offsets(datawin_path)
    if parsed is None:
        return None
    data, chunks = parsed
    agrp = chunks.get("AGRP")
    if not agrp:
        return None
    off, ln = agrp[0]
    body = data[off:off + ln]
    if len(body) < 8:
        return None
    count = _st.unpack("<I", body[:4])[0]
    if count < 2:
        # butterscotch's count==1 heuristic reads entry strings; an audio
        # group table with one entry is exotic (Void Stranger ships 3) —
        # indeterminate is the honest answer and fails closed.
        return None
    if len(body) < 4 + 4 * count:
        return None
    ptrs = [_st.unpack("<I", body[4 + 4 * i:8 + 4 * i])[0] for i in range(count)]
    if any(p == 0 or p >= len(data) for p in ptrs[:2]):
        return None
    if not (ptrs[1] > ptrs[0]):
        return None
    diff = ptrs[1] - ptrs[0]
    return bool(diff >= 8)


def _flatten_instance(inst):
    """instance dict -> flat {dotted.path: scalar} cell map (dict recursion
    only; lists are leaf values, matching normalize_dump granularity)."""
    out = {}

    def rec(prefix, v):
        if isinstance(v, dict):
            for k, vv in v.items():
                rec((prefix + "." + k) if prefix else k, vv)
        else:
            out[prefix] = v
    rec("", inst)
    return out


def compare_dumps_crossgen(dump_orig_path, dump_reb_path,
                           orig_datawin=None, reb_datawin=None):
    """Artifact-aware frame-dump comparison for cross-generation pairs.

    Same normalize_dump discipline as test_compile_feasibility.compare_dumps
    (method refs + wall-clock cells), then divergence classification: every
    diverging instance cell is either a DOCUMENTED harness-artifact mask
    (narrow, enumerated) or a genuine divergence. Generation detection comes
    from the blob pair itself (orig_datawin/reb_datawin paths); masks are
    inactive when detection is indeterminate or the pair is same-generation.

    Returns (status, summary, masks):
      status   "identical" | "masked" | "diverged"  (None = dumps missing)
      summary  human-readable divergence/mask detail (empty when identical)
      masks    list of {instance, object, cell, original_value,
                        rebuilt_value, justification} — evidence-grade,
                        enumerable, never suppressing genuine divergence
    """
    if not (os.path.exists(dump_orig_path) and os.path.exists(dump_reb_path)):
        return None, "one or both frame dumps missing", []
    a = base.normalize_dump(json.load(open(dump_orig_path)))
    b = base.normalize_dump(json.load(open(dump_reb_path)))
    if a == b:
        return "identical", "", []

    gen_orig = detect_gen202414(orig_datawin) if orig_datawin else None
    gen_reb = detect_gen202414(reb_datawin) if reb_datawin else None
    crossgen = (gen_orig is not None and gen_reb is not None
                and gen_orig != gen_reb)

    masks = []
    genuine = []
    masked_scroll_keys = set()  # "ctrl_scroll_add"-style keys masked (cycle deps)

    def mask_entry(iid, obj, cell, va, vb, why):
        masks.append({
            "instance": iid,
            "object": obj,
            "cell": cell,
            "original_value": va,
            "rebuilt_value": vb,
            "justification": why,
        })

    # ---- top-level key parity ----
    for key in sorted(set(a) | set(b)):
        if key not in a:
            genuine.append("%s: only in rebuilt" % key)
        elif key not in b:
            genuine.append("%s: only in original" % key)

    # ---- instances: per-cell classification ----
    ia = {i.get("instanceId"): i for i in a.get("instances", [])}
    ib = {i.get("instanceId"): i for i in b.get("instances", [])}
    only_a = sorted(set(ia) - set(ib))
    only_b = sorted(set(ib) - set(ia))
    for iid in only_a:
        genuine.append("instance %s (%s): only-in-original"
                       % (iid, ia[iid].get("objectName")))
    for iid in only_b:
        genuine.append("instance %s (%s): only-in-rebuilt"
                       % (iid, ib[iid].get("objectName")))

    # first pass: depth + direct string_width cells; scroll_x depends on its
    # cycle cell being masked, so it is classified in a second pass.
    deferred_scroll_x = []
    for iid in sorted(set(ia) & set(ib)):
        fa = _flatten_instance(ia[iid])
        fb = _flatten_instance(ib[iid])
        obj = ia[iid].get("objectName")
        for cell in sorted(set(fa) | set(fb)):
            va = fa.get(cell, "<absent>")
            vb = fb.get(cell, "<absent>")
            if va == vb:
                continue
            loc = "instance %s (%s) cell %s" % (iid, obj, cell)
            if cell == "depth":
                # mask: cross-generation, the >=2024.14 side reads exactly 0,
                # the pre-2024.14 side nonzero. Anything else is genuine.
                new_side = vb if gen_reb else va
                old_side = va if gen_reb else vb
                if (crossgen and new_side == 0
                        and isinstance(old_side, (int, float))
                        and not isinstance(old_side, bool) and old_side != 0):
                    mask_entry(iid, obj, cell, va, vb,
                               "butterscotch never seeds room-layer depth on >=2024.14 "
                               "blobs (runner.c DataWin_isVersionOlder gate): the "
                               "new-generation side reads depth 0 for any instance "
                               "whose depth is never written at runtime, regardless "
                               "of the byte-correct layer depth in the artifact "
                               "(proven independently by the UTMT room decode). "
                               "Unmeasurable by this harness, not evidence of a defect.")
                else:
                    genuine.append("%s: %r vs %r" % (loc, va, vb))
                continue
            if (cell.startswith("selfVariables.") and obj == SCROLL_WIDTH_OBJECT
                    and cell[len("selfVariables."):] in SCROLL_WIDTH_CELLS):
                key = cell[len("selfVariables."):]
                feeding, cycle = SCROLL_WIDTH_CELLS[key]
                sva = ia[iid].get("selfVariables", {}).get(feeding)
                svb = ib[iid].get("selfVariables", {}).get(feeding)
                strings_equal = (sva == svb)
                if cycle is not None:
                    deferred_scroll_x.append((iid, obj, cell, va, vb, key,
                                              feeding, cycle, strings_equal))
                    continue
                if crossgen and strings_equal:
                    masked_scroll_keys.add(key)
                    mask_entry(iid, obj, cell, va, vb,
                               "obj_menu scroll width is string_width(%s) verbatim "
                               "(tree/gml/gml_Object_obj_menu_Create_0.gml/Step_0.gml); "
                               "the feeding string compares identical and the font "
                               "artifact is byte-exact donor-vs-compiled — the width "
                               "difference is cross-generation FONT measurement inside "
                               "the butterscotch harness, not content." % feeding)
                else:
                    genuine.append("%s: %r vs %r" % (loc, va, vb))
                continue
            genuine.append("%s: %r vs %r" % (loc, va, vb))

    # second pass: scroll_x cells mask only through their cycle-length cell
    for iid, obj, cell, va, vb, key, feeding, cycle, strings_equal in deferred_scroll_x:
        loc = "instance %s (%s) cell %s" % (iid, obj, cell)
        if crossgen and strings_equal and cycle in masked_scroll_keys:
            mask_entry(iid, obj, cell, va, vb,
                       "obj_menu %s cycles within [-string_width(%s), 0] "
                       "(Step_0.gml); the cycle length is a documented measurement "
                       "artifact mask, so the position inside the cycle is harness "
                       "noise of the same origin." % (key, feeding))
        else:
            genuine.append("%s: %r vs %r" % (loc, va, vb))

    # ---- non-instance top-level keys: strict deep comparison ----
    for key in sorted(set(a) & set(b)):
        if key == "instances":
            continue
        if a[key] != b[key]:
            genuine.append("%s: %s vs %s"
                           % (key, str(a[key])[:80], str(b[key])[:80]))

    parts = []
    if masks:
        parts.append("HARNESS-ARTIFACT MASKS (%d documented cells — evidence, not suppression):"
                     % len(masks))
        for m in masks[:24]:
            parts.append("  ~ instance %s (%s) %s: %r vs %r"
                         % (m["instance"], m["object"], m["cell"],
                            m["original_value"], m["rebuilt_value"]))
        if len(masks) > 24:
            parts.append("  ~ ... and %d more (full list in result json harness_masks)"
                         % (len(masks) - 24))
    if genuine:
        parts.append("GENUINE DIVERGENCES (%d):" % len(genuine))
        for g in genuine[:24]:
            parts.append("  ! " + g)
        if len(genuine) > 24:
            parts.append("  ! ... and %d more" % (len(genuine) - 24))

    if genuine:
        return "diverged", "\n".join(parts), masks
    if masks:
        return "masked", "\n".join(parts), masks
    return ("diverged",
            "dumps differ but no classifiable divergence was located "
            "(harness contract drift — refusing to call this a mask)", [])


def compute_verdict(failures, mask_count):
    """The gate verdict: FAIL on any failure; otherwise PASS_WITH_MASKS when
    documented harness-artifact masks fired, PASS when fully clean. Both PASS
    shapes exit 0 — the distinction exists so a fully-clean artifact never
    reads identical to a partially-masked one."""
    if failures:
        return "FAIL"
    return "PASS_WITH_MASKS" if mask_count else "PASS"


def strip_meta(suite_path, workdir):
    """Write a runner-consumable copy of the suite (numeric frame keys only).
    Returns (runner_path, meta dict)."""
    suite = json.load(open(suite_path))
    meta = suite.get("_meta", {})
    runner = {k: v for k, v in suite.items() if k != "_meta"}
    runner_path = os.path.join(workdir, "suite-runner-inputs.json")
    with open(runner_path, "w") as f:
        json.dump(runner, f)
    return runner_path, meta


def run_playback(datawin_dir, label, workdir, inputs, exit_frame, dump_frame, seed,
                 capture_frames=None, save_dir_override=None):
    """Run butterscotch input playback headless (absolute-path safe).

    capture_frames: optional sorted list of frame numbers at which the harness
    captures the rendered framebuffer to PNG (observation only — upstream
    --screenshot/--screenshot-at-frame, hook sits post-Runner_drawGUI pre-present
    in loop.c; costs one glReadPixels each, no effect on game state)."""
    datawin_dir = os.path.abspath(datawin_dir)
    save_dir = (save_dir_override if save_dir_override is not None
                else tempfile.mkdtemp(prefix=f"bt-save-{label}-", dir=workdir))
    log_path = os.path.join(workdir, f"bt-{label}.log")
    dump_path = os.path.join(workdir, f"bt-{label}-f{dump_frame}.json")
    cmd = [
        base.BUTTERSCOTCH,
        os.path.join(datawin_dir, "data.win"),
        "--headless",
        "--playback-inputs", inputs,
        "--exit-at-frame", str(exit_frame),
        "--seed", str(seed),
        "--trace-frames",
        "--disable-log-colours",
        "--save-folder", save_dir,
        "--dump-frame-json", str(dump_frame),
        "--dump-frame-json-file", dump_path,
    ]
    if capture_frames:
        # absolute pattern — the runner resolves relative output paths against
        # the game dir, which would write captures into original/ or the rebuilt
        # artifact dir. %d is the frame number.
        cmd += ["--screenshot", os.path.join(workdir, f"px-{label}-f%d.png")]
        for cf in capture_frames:
            cmd += ["--screenshot-at-frame", str(cf)]
    with open(log_path, "w") as log:
        proc = subprocess.run(cmd, cwd=datawin_dir, stdout=log,
                      stderr=subprocess.STDOUT, timeout=900)
    return log_path, dump_path, save_dir, proc.returncode

# ----------------------------------------------------------------------
# Multi-boot chain verification (phase 1.5 WS1, 2026-11-30)
# ----------------------------------------------------------------------
# The demon-court accusation ladder cannot be covered in a single boot: its
# counters persist in save.vs and the decisive increments happen in exit_game
# (the game-end handler) while the player is in a death state. The continue
# path is voider-poisoned (gameover/orange continue alarms set voider=true,
# which disqualifies every accusation), so chaining inside one session is
# impossible BY DESIGN of the game itself. But FRESH BOOTS reload the save
# with voider=false — so N sequential harness runs sharing one --save-folder
# per side cross the accusation-0 threshold ([4,2]>2) in exactly 3 death-quits
# plus a fourth trigger boot. Counter math, timing windows and the empirical
# basis live in tools/verify/demoncourt_chain.json and
# out/phase15-demoncourt-report.md.

import re as _re
import struct as _struct


def read_ds_grid_write(hexstr):
    """Parse a ds_grid_write hex payload into ((x,y)->value cells, (w,h)).

    Wire format (butterscotch vm_builtins.c builtin_ds_grid_write, mirroring
    GameMaker-HTML5 variable_WriteValue): u32 magic 603, u32 width, u32
    height, then cells column-major (x outer, y inner). Per cell: u32 type
    tag — 0 REAL f64, 1 STRING (u32 len + bytes), 2 ARRAY (u32 len + nested
    values), 5 UNDEFINED (no payload), 7 INT32 u32, 10 INT64 i64, 13 BOOL
    f64. Raises ValueError on unknown tags — a corrupt or unexpected payload
    must fail the comparison, never parse silently wrong."""
    raw = bytes.fromhex(hexstr)
    pos = 0

    def u32():
        nonlocal pos
        v = _struct.unpack("<I", raw[pos:pos + 4])[0]
        pos += 4
        return v

    def read_value(tag):
        nonlocal pos
        if tag == 0:
            v = _struct.unpack("<d", raw[pos:pos + 8])[0]
            pos += 8
            return v
        if tag == 7:
            v = u32()
            return v - 2 ** 32 if v >= 2 ** 31 else v
        if tag == 13:
            v = _struct.unpack("<d", raw[pos:pos + 8])[0]
            pos += 8
            return bool(v)
        if tag == 10:
            v = _struct.unpack("<q", raw[pos:pos + 8])[0]
            pos += 8
            return v
        if tag == 1:
            ln = u32()
            v = raw[pos:pos + ln].decode("utf-8", "replace")
            pos += ln
            return v
        if tag == 5:
            return None
        if tag == 2:
            ln = u32()
            return [read_value(u32()) for _ in range(ln)]
        raise ValueError(f"unknown ds_grid_write value tag {tag}")

    magic = u32()
    width = u32()
    height = u32()
    if magic != 603:
        raise ValueError(f"ds_grid_write magic {magic} != 603")
    cells = {}
    for x in range(width):
        for y in range(height):
            cells[(x, y)] = read_value(u32())
    return cells, (width, height)


def save_player_info_cells(save_dir):
    """(cells, size) of the ds_player_info grid in save.vs, or None if absent
    or unparseable (the caller decides whether that is a failure)."""
    path = os.path.join(save_dir, "save.vs")
    if not os.path.exists(path):
        return None
    text = open(path, encoding="utf-8", errors="replace").read()
    m = _re.search(r'Player Info="([^"]*)"', text)
    if not m:
        return None
    try:
        return read_ds_grid_write(m.group(1))
    except ValueError:
        return None


def load_chain_spec(chain_path):
    """Load and validate the chain spec. Returns (spec, error) — error None on
    success. Fail-closed validation: a malformed spec is a harness error, not
    a skipped stage."""
    try:
        spec = json.load(open(chain_path))
    except Exception as ex:
        return None, f"chain spec unreadable: {ex}"
    boots = spec.get("boots")
    if not isinstance(boots, list) or not boots:
        return None, "chain spec has no boots list"
    for i, boot in enumerate(boots):
        for key in ("inputs", "exit_frame", "dump_frame"):
            if key not in boot:
                return None, f"chain boot {i} missing '{key}'"
        if int(boot["dump_frame"]) >= int(boot["exit_frame"]):
            return None, f"chain boot {i}: dump_frame must precede exit_frame"
    return spec, None


def resolve_chain_inputs(inputs_ref, workdir, name):
    """Resolve a boot's inputs reference into a runner-consumable json file.

    Two forms: 'path.json' (whole file is the input map) or
    'path.json#section' (one key of a multi-section file — boots 0-2 share
    tools/verify/chainboot-inputs.json this way)."""
    if "#" in inputs_ref:
        path, section = inputs_ref.split("#", 1)
    else:
        path, section = inputs_ref, None
    full = path if os.path.isabs(path) else os.path.join(REPO, path)
    data = json.load(open(full))
    if section is not None:
        data = data[section]
    out_path = os.path.join(workdir, f"chain-{name}-inputs.json")
    with open(out_path, "w") as f:
        json.dump(data, f)
    return out_path


def run_chain_boots(datawin_dir, label, chain_dir, boots, seed):
    """Run one side's boot sequence against a single persistent save folder.

    Returns a list of per-boot dicts: log/dump paths, parsed log facts,
    post-boot save snapshot (volatile-masked text), decoded ds_player_info
    cells, and the runner return code. Never raises on game-level trouble —
    the comparison layer judges; this layer records."""
    save_dir = os.path.join(chain_dir, f"save-{label}")
    os.makedirs(save_dir, exist_ok=True)
    results = []
    for index, boot in enumerate(boots):
        inputs = resolve_chain_inputs(boot["inputs"], chain_dir, f"{label}-boot{index}")
        exit_frame = int(boot["exit_frame"])
        dump_frame = int(boot["dump_frame"])
        blabel = f"chain-{label}-boot{index}"
        log_path, dump_path, _save, rc = run_playback(
            datawin_dir, blabel, chain_dir, inputs, exit_frame, dump_frame, seed,
            save_dir_override=save_dir)
        # snapshot the save exactly as this boot left it — the NEXT boot
        # overwrites save.vs, so per-boot comparison needs the copy
        save_copy = os.path.join(chain_dir, f"save-{label}-boot{index}.vs")
        save_src = os.path.join(save_dir, "save.vs")
        masked_text = None
        if os.path.exists(save_src):
            raw_text = open(save_src, encoding="utf-8", errors="replace").read()
            with open(save_copy, "w") as f:
                f.write(raw_text)
            masked_text = mask_volatile(raw_text)
        # backup rotation snapshot — the deathwrite boot's coverage evidence lives
        # here (scr_savebackup copies the death-written save before the exit write
        # rewrites save.vs; phase 1.5 deathsave chain)
        masked_backups = {}
        for backup_name in ("save_backup_1.vs", "save_backup_2.vs"):
            backup_src = os.path.join(save_dir, backup_name)
            if os.path.exists(backup_src):
                raw_backup = open(backup_src, encoding="utf-8", errors="replace").read()
                copy_path = os.path.join(chain_dir, f"{backup_name[:-3]}-{label}-boot{index}.vs")
                with open(copy_path, "w") as f:
                    f.write(raw_backup)
                masked_backups[backup_name] = {
                    "text": raw_backup,
                    "masked": mask_volatile(raw_backup),
                    "copy": copy_path,
                }
        parsed = base.parse_log(log_path)
        results.append({
            "index": index,
            "name": boot.get("name", f"boot{index}"),
            "log": log_path,
            "dump": dump_path,
            "rc": rc,
            "parsed": parsed,
            "masked_save": masked_text,
            "masked_backups": masked_backups,
            "player_info": save_player_info_cells(save_dir),
        })
    return results


def compare_chain(spec, orig_results, reb_results, workdir, orig_datawin, reb_datawin):
    """Pairwise original-vs-rebuilt comparison of a chain: per-boot room
    sequence, errors, completion, frame segments, full-state dump comparison
    (same cross-generation mask discipline as the single-run stage), per-boot
    save comparison (volatile-masked), and the spec's expectations (counter
    math pin + final-boot court evidence) verified against BOTH sides
    independently. Returns (evidence, failures, harness_masks, boot_reports)."""
    evidence = []
    failures = []
    harness_masks = []
    boot_reports = []
    boots = spec["boots"]

    for boot, ro, rr in zip(boots, orig_results, reb_results):
        name = boot.get("name", f"boot{ro['index']}")
        report = {"boot": name, "exit_frame": boot["exit_frame"]}
        po, pr = ro["parsed"], rr["parsed"]

        # --- completion / runtime errors per side ---
        for side, p, rc in (("orig", po, ro["rc"]), ("rebuilt", pr, rr["rc"])):
            if not p["completed"]:
                failures.append(f"chain {name} {side}: did not reach exit frame {boot['exit_frame']}")
            if not p["clean_exit"]:
                failures.append(f"chain {name} {side}: no clean-exit marker (game-end handler never ran — "
                                f"the death-quit increment could not happen)")
            if p["errors"]:
                failures.append(f"chain {name} {side}: runtime errors {p['errors'][:3]}")
            if rc != 0:
                failures.append(f"chain {name} {side}: runner exit code {rc}")

        # --- room sequence exact ---
        seq_o = [(a, b) for _, a, b in po["transitions"]]
        seq_r = [(a, b) for _, a, b in pr["transitions"]]
        if seq_o != seq_r:
            failures.append(f"chain {name}: ROOM SEQUENCE DIVERGENCE orig {seq_o[:6]} vs rebuilt {seq_r[:6]}")
        else:
            report["transitions"] = len(seq_o)

        # --- per-room frame counts (+-1 jitter, same as single-run) ---
        segs_o, segs_r = po["segments"], pr["segments"]
        if len(segs_o) != len(segs_r):
            failures.append(f"chain {name}: room segment count differs ({len(segs_o)} vs {len(segs_r)})")
        else:
            hard = [(s["room"], s["frames"], r["frames"])
                    for s, r in zip(segs_o, segs_r) if abs(s["frames"] - r["frames"]) > 1]
            if hard:
                failures.append(f"chain {name}: PER-ROOM FRAME COUNT DIVERGENCE beyond +-1: {hard[:4]}")

        # --- full-state dump comparison ---
        if not (os.path.exists(ro["dump"]) and os.path.exists(rr["dump"])):
            failures.append(f"chain {name}: frame dump missing (state comparison impossible)")
        else:
            status, summary, masks = compare_dumps_crossgen(ro["dump"], rr["dump"], orig_datawin, reb_datawin)
            harness_masks.extend(masks)
            if status == "identical":
                report["dump"] = "identical"
            elif status == "masked":
                report["dump"] = f"masked ({len(masks)} documented)"
            elif status == "diverged":
                failures.append(f"chain {name}: FRAME DUMP DIVERGENCE at frame {boot['dump_frame']}:\n{summary}")
            else:
                failures.append(f"chain {name}: frame dump comparison indeterminate: {summary}")

        # --- per-boot save comparison (volatile-masked) ---
        if ro["masked_save"] is None or rr["masked_save"] is None:
            missing = [s for s, r in (("orig", ro), ("rebuilt", rr)) if r["masked_save"] is None]
            failures.append(f"chain {name}: save.vs missing on {'/'.join(missing)}")
        elif ro["masked_save"] != rr["masked_save"]:
            la, lb = ro["masked_save"].splitlines(), rr["masked_save"].splitlines()
            diffs = [f"  {x.split('=')[0]}: {x[:60]}... vs {y[:60]}..."
                     for x, y in zip(la, lb) if x != y][:6]
            if len(la) != len(lb):
                diffs.append(f"  line count differs: {len(la)} vs {len(lb)}")
            failures.append(f"chain {name}: SAVE DIVERGENCE original vs rebuilt (beyond volatile cells):\n"
                            + "\n".join(diffs))
        else:
            report["save"] = "identical (volatile-masked)"

        # --- per-boot backup rotation comparison (volatile-masked) ---
        for backup_name in ("save_backup_1.vs", "save_backup_2.vs"):
            bo = ro.get("masked_backups", {}).get(backup_name)
            br = rr.get("masked_backups", {}).get(backup_name)
            if bo is None and br is None:
                continue  # rotation legitimately absent in very short boots
            if bo is None or br is None:
                failures.append(f"chain {name}: {backup_name} present on one side only — "
                                f"scr_savebackup rotation asymmetric")
            elif bo["masked"] != br["masked"]:
                failures.append(f"chain {name}: {backup_name} DIVERGENCE original vs rebuilt "
                                f"(beyond volatile cells)")

        # --- spec expectations per side (chain integrity, not just parity) ---
        expect = boot.get("expect", {})
        cells_expect = expect.get("player_info_cells", {})
        if cells_expect or expect.get("room_cell"):
            for side, res in (("orig", ro), ("rebuilt", rr)):
                pi = res["player_info"]
                if pi is None:
                    failures.append(f"chain {name} {side}: save.vs Player Info grid unparseable/missing — "
                                    f"cannot verify chain counter math")
                    continue
                cells, _size = pi
                for key, want in cells_expect.items():
                    xs, ys = key.split(",")
                    got = cells.get((int(xs), int(ys)))
                    if isinstance(got, float) and got == int(got):
                        got = int(got)
                    if got != want:
                        failures.append(f"chain {name} {side}: ds_player_info[{key}] = {got!r}, "
                                        f"expected {want!r} — the death-quit counter chain broke "
                                        f"(exit_game increment or persistence wrong)")
                if expect.get("room_cell"):
                    got = cells.get((6, 0))
                    if got != expect["room_cell"]:
                        failures.append(f"chain {name} {side}: save room cell [6,0] = {got!r}, "
                                        f"expected {expect['room_cell']!r} — respawn continuity broken")
            report["counters"] = dict(cells_expect)

        # --- backup-rotation cell expectations (deathwrite coverage pin) ---
        backup_expect = expect.get("backup_player_info_cells", {})
        if backup_expect:
            for side, res in (("orig", ro), ("rebuilt", rr)):
                entry = res.get("masked_backups", {}).get("save_backup_1.vs")
                if entry is None:
                    failures.append(f"chain {name} {side}: save_backup_1.vs missing — "
                                    f"deathwrite backup evidence unverifiable")
                    continue
                m = _re.search(r'Player Info="([^"]*)"', entry["text"])
                if not m:
                    failures.append(f"chain {name} {side}: backup Player Info unparseable")
                    continue
                bcells, _bsize = read_ds_grid_write(m.group(1))
                for key, want in backup_expect.items():
                    xs, ys = key.split(",")
                    got = bcells.get((int(xs), int(ys)))
                    if isinstance(got, float) and got == int(got):
                        got = int(got)
                    if got != want:
                        failures.append(f"chain {name} {side}: save_backup_1 ds_player_info[{key}] "
                                        f"= {got!r}, expected {want!r} — the backup does NOT carry "
                                        f"the pre-exit-write death state: death-triggered scr_savegame "
                                        f"coverage unproven")

        # --- log-event expectations: message must appear inside a frame window ---
        for levent in expect.get("log_events", []):
            for side, res in (("orig", ro), ("rebuilt", rr)):
                if not os.path.exists(res["log"]):
                    failures.append(f"chain {name} {side}: log missing — log-event evidence unverifiable")
                    continue
                log_lines = open(res["log"], encoding="utf-8", errors="replace").read().splitlines()
                msg = levent["message"]
                min_frame = levent.get("min_frame", 0)
                max_frame = levent.get("max_frame", boot["exit_frame"])
                hit = False
                last_frame = 0
                for ln in log_lines:
                    fm = _re.match(r"Frame (\d+)", ln)
                    if fm:
                        last_frame = int(fm.group(1))
                    if msg in ln and min_frame <= last_frame <= max_frame:
                        hit = True
                        break
                if not hit:
                    failures.append(f"chain {name} {side}: log message {msg!r} absent in frames "
                                    f"[{min_frame},{max_frame}] — mid-run write evidence unproven")
                else:
                    report.setdefault("log_events", []).append(msg)

        boot_reports.append(report)

    # --- object/global-level dump expectations: any boot may carry them ---
    for boot, ro, rr in zip(boots, orig_results, reb_results):
        name = boot.get("name", f"boot{boot['exit_frame']}")
        final_expect = boot.get("expect", {}).get("final_dump_expectations", {})
        if not final_expect:
            continue
        for side, res in (("orig", ro), ("rebuilt", rr)):
            if not os.path.exists(res["dump"]):
                failures.append(f"chain {name} {side}: no dump — final-state evidence unverifiable")
                continue
            dump = json.load(open(res["dump"]))
            names = {i["objectName"] for i in dump.get("instances", [])}
            for obj in final_expect.get("absent_objects", []):
                if obj in names:
                    failures.append(f"chain {name} {side}: {obj} still present at frame "
                                    f"{boot['dump_frame']} — expected-absent object survives")
            for obj in final_expect.get("present_objects", []):
                if obj not in names:
                    failures.append(f"chain {name} {side}: {obj} missing at frame "
                                    f"{boot['dump_frame']} — expected object absent")
            if "player_state" in final_expect:
                players = [i for i in dump.get("instances", []) if i["objectName"] == "obj_player"]
                if not players:
                    failures.append(f"chain {name} {side}: obj_player absent — expected player present")
                elif players[0].get("selfVariables", {}).get("state") != final_expect["player_state"]:
                    failures.append(f"chain {name} {side}: player state "
                                    f"{players[0].get('selfVariables', {}).get('state')} != "
                                    f"{final_expect['player_state']}")
            if "global_pause" in final_expect:
                pause = dump.get("globalVariables", {}).get("pause")
                if pause != final_expect["global_pause"]:
                    failures.append(f"chain {name} {side}: global.pause {pause} != "
                                    f"{final_expect['global_pause']}")
            for var, want in final_expect.get("global_vars", {}).items():
                got = dump.get("globalVariables", {}).get(var)
                if got != want:
                    failures.append(f"chain {name} {side}: global.{var} {got} != {want} at frame "
                                    f"{boot['dump_frame']}")
        evidence.append(boot.get("expect", {}).get(
            "final_evidence_label",
            f"chain {name}: final-state expectations verified per spec "
            f"on any side passing the checks above"))


    return evidence, failures, harness_masks, boot_reports


def run_chain(chain_path, original, rebuilt, workdir, evidence, failures, harness_masks):
    """Chain-mode entry: run both sides' boot sequences (sides parallel, boots
    sequential), then compare. Returns a results dict for the report json, or
    None on harness-level spec error (failures already appended)."""
    spec, error = load_chain_spec(chain_path)
    if error:
        failures.append(f"CHAIN HARNESS ERROR: {error}")
        return None
    seed = int(spec.get("seed", 1337))
    # per-spec subdirectory — multiple chains in one verification run must not
    # share save folders or artifact names (phase 1.5: demoncourt + deathsave lineages)
    stem = os.path.splitext(os.path.basename(chain_path))[0]
    chain_dir = os.path.join(workdir, "chain" if stem == "demoncourt_chain" else f"chain-{stem}")
    os.makedirs(chain_dir, exist_ok=True)
    print(f"  chain: {len(spec['boots'])} boots x 2 sides (sides parallel, boots sequential) ...", flush=True)
    t0 = time.time()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_o = pool.submit(run_chain_boots, original, "orig", chain_dir, spec["boots"], seed)
        fut_r = pool.submit(run_chain_boots, rebuilt, "rebuilt", chain_dir, spec["boots"], seed)
        orig_results = fut_o.result()
        reb_results = fut_r.result()
    elapsed = time.time() - t0
    print(f"  chain: all boots done in {elapsed:.1f}s", flush=True)

    ce, cf, cm, boot_reports = compare_chain(
        spec, orig_results, reb_results, workdir,
        os.path.join(original, "data.win"), os.path.join(rebuilt, "data.win"))
    evidence.extend(ce)
    failures.extend(cf)
    harness_masks.extend(cm)
    if not cf:
        evidence.append(f"chain: all {len(spec['boots'])} boots behaviorally identical original-vs-rebuilt "
                        f"(room sequences, frame counts, state dumps, per-boot saves) in {elapsed:.1f}s")
    return {
        "spec": os.path.abspath(chain_path),
        "elapsed_seconds": round(elapsed, 1),
        "boots": boot_reports,
        "side_failure_free": not cf,
    }


def parse_ini(path):
    """Minimal INI parse sufficient for save.vs verification."""
    sections = {}
    current = None
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.rstrip("\n")
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections[current] = {}
        elif "=" in line and current is not None:
            key, _, val = line.partition("=")
            val = val.strip()
            if len(val) >= 2 and val.startswith('"') and val.endswith('"'):
                val = val[1:-1]
            sections[current][key.strip()] = val
    return sections


def _ds_value_span(data, pos):
    """Byte length of one typed ds_stream value starting at pos (pos points at
    the u32 type tag). Mirrors dsStreamWriteValue layout in butterscotch
    vm_builtins.c: tag 0 REAL (4+8), 1 STRING (4+4+len), 2 ARRAY (4+4+nested),
    5 UNDEFINED (4), 7 INT32 (4+4), 10 INT64 (4+8), 13 BOOL (4+8). Returns
    total bytes including the tag. Raises ValueError on unknown tags — fail
    closed, never mask the wrong bytes."""
    import struct as _st
    if pos + 4 > len(data):
        raise ValueError("truncated ds value tag")
    tag = _st.unpack("<I", data[pos:pos + 4])[0]
    if tag == 0 or tag == 10 or tag == 13:
        return 12
    if tag == 7:
        return 8
    if tag == 5:
        return 4
    if tag == 1:
        ln = _st.unpack("<I", data[pos + 4:pos + 8])[0]
        return 8 + ln
    if tag == 2:
        ln = _st.unpack("<I", data[pos + 4:pos + 8])[0]
        total = 8
        cursor = pos + 8
        for _ in range(ln):
            step = _ds_value_span(data, cursor)
            total += step
            cursor += step
        return total
    raise ValueError(f"unknown ds value tag {tag}")


def structural_mask_hex(payload_hex, key):
    """Zero the volatile PAYLOAD bytes (not type tags, not lengths) of the
    STRUCTURAL_VOLATILE entries for INI key, located by cell coordinate in the
    ds_grid_write/ds_list_write wire format. Returns the masked hex string, or
    the input unchanged when the entry is absent or the payload fails to parse
    structurally (a corrupt payload is caught by the strict comparison — the
    mask must never paper over it)."""
    import struct as _st
    entry = STRUCTURAL_VOLATILE.get(key)
    if not entry:
        return payload_hex
    try:
        data = bytes.fromhex(payload_hex)
    except ValueError:
        return payload_hex
    zero_ranges = []
    try:
        if entry["kind"] == "grid":
            width = _st.unpack("<I", data[4:8])[0]
            height = _st.unpack("<I", data[8:12])[0]
            pos = 12
            cells = {}
            for x in range(width):
                for y in range(height):
                    span = _ds_value_span(data, pos)
                    cells[(x, y)] = (pos, span)
                    pos += span
            for cell in entry["cells"]:
                if cell not in cells:
                    return payload_hex
                cpos, cspan = cells[cell]
                # tag u32 preserved; zero everything after it
                zero_ranges.append((cpos + 4, cpos + cspan))
        else:  # list
            length = _st.unpack("<I", data[4:8])[0]
            pos = 8
            items = {}
            for i in range(length):
                span = _ds_value_span(data, pos)
                items[i] = (pos, span)
                pos += span
            for idx in entry["cells"]:
                if idx not in items:
                    return payload_hex
                ipos, ispan = items[idx]
                zero_ranges.append((ipos + 4, ipos + ispan))
    except (ValueError, KeyError, IndexError) as ex:
        # structurally unexpected payload — leave unmasked; the exact comparison
        # will decide (and fail if genuinely divergent). Never mask blindly.
        print(f"  note: structural mask skipped for {key}: {ex}", file=sys.stderr)
        return payload_hex
    chars = list(payload_hex)
    for lo, hi in zero_ranges:
        for i in range(lo * 2, hi * 2):
            chars[i] = "0"
    return "".join(chars)


def mask_volatile(ini_text):
    """Zero the empirically-pinned wall-clock volatile hex windows in save.vs."""
    out = []
    for line in ini_text.splitlines(keepends=True):
        key, sep, _ = line.partition("=")
        if sep and key in VOLATILE_MASKS and '"' in line:
            head, rest = line.split('"', 1)
            payload, tail = rest.rsplit('"', 1)
            chars = list(payload)
            for lo, hi, anchor in VOLATILE_MASKS[key]:
                if anchor == "end":
                    lo, hi = len(chars) + lo, len(chars) + hi
                for i in range(max(0, lo), min(hi, len(chars))):
                    chars[i] = "0"
            line = head + '"' + "".join(chars) + '"' + tail
        if sep and key in STRUCTURAL_VOLATILE and '"' in line:
            head, rest = line.split('"', 1)
            payload, tail = rest.rsplit('"', 1)
            line = head + '"' + structural_mask_hex(payload, key) + '"' + tail
        out.append(line)
    return "".join(out)


def verify_save(save_dir, label, evidence, failures):
    """Save-write-verify cycle for one run. Returns dict of facts or None."""
    save_path = os.path.join(save_dir, "save.vs")
    facts = {"label": label, "save_present": False}
    if not os.path.exists(save_path):
        failures.append(f"SAVE MISSING in {label} run: scr_savegame never wrote save.vs")
        return facts
    facts["save_present"] = True
    ini_text = open(save_path, encoding="utf-8", errors="replace").read()
    sections = parse_ini(save_path)
    facts["path"] = save_path
    facts["bytes"] = os.path.getsize(save_path)

    required_keys = ("room", "theroom", "Player Info", "Equipment", "Rcrds", "Cheats")
    if "Save1" not in sections:
        failures.append(f"save.vs ({label}) has no [Save1] section — structurally invalid INI")
    else:
        missing = [k for k in required_keys if k not in sections["Save1"]]
        if missing:
            failures.append(f"save.vs ({label}) missing keys {missing} — structurally invalid INI")
        else:
            evidence.append(f"{label}: save.vs structurally valid (Save1 section, "
                            f"{len(sections['Save1'])} keys, theroom={sections['Save1']['theroom']})")
            facts["theroom"] = sections["Save1"]["theroom"]
            player_info = sections["Save1"]["Player Info"]
            if len(player_info) < 200 or any(c not in "0123456789ABCDEFabcdef" for c in player_info[:200]):
                failures.append(f"save.vs ({label}) Player Info grid is not valid hex — corrupt ds_grid_write")
            else:
                facts["player_info_len"] = len(player_info)

    for backup in ("save_backup_1.vs", "save_backup_2.vs", "settings.vs"):
        facts[backup] = os.path.exists(os.path.join(save_dir, backup))
    if not facts["save_backup_1.vs"] or not facts["save_backup_2.vs"]:
        failures.append(f"{label}: save backups missing (scr_savebackup rotation broken)")
    else:
        evidence.append(f"{label}: save backup rotation present (save_backup_1/2.vs)")

    facts["masked_text"] = mask_volatile(ini_text)
    return facts

# ----------------------------------------------------------------------
# Pixel comparison stage (phase 2, 2026-11-30)
# ----------------------------------------------------------------------
# Rendered-output comparison: the harness captures the framebuffer at the pinned
# frames of tools/verify/pixel_frames.json during BOTH playbacks (upstream
# screenshot mechanism — post-Runner_drawGUI, pre-present, default framebuffer,
# RGBA flipped upright, alpha forced opaque). Comparison is perceptual-with-
# tolerance, never byte-exact-by-fiat: a byte-identical PNG pair is reported as
# exact, but pairs that differ bytewise are decoded and compared per-channel
# with the calibrated tolerance above. Calibration measured ZERO self-noise on
# this harness — the tolerance is pure insurance, documented in pixel_frames.json.

def _decode_png_rgb(path):
    """Decode a PNG to (width, height, bytes-of-RGB-rows). Prefers PIL; falls
    back to a minimal pure-python decoder supporting the shapes stb_image_write
    emits (8-bit colortype 2/6, non-interlaced, all 5 row filters)."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            rgb = im.convert("RGB")
            return rgb.size[0], rgb.size[1], rgb.tobytes()
    except ImportError:
        pass
    import struct
    import zlib
    raw = open(path, "rb").read()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"not a png: {path}")
    pos = 8
    width = height = colortype = None
    idat = b""
    while pos < len(raw):
        (length,) = struct.unpack(">I", raw[pos:pos + 4])
        ctype = raw[pos + 4:pos + 8]
        body = raw[pos + 8:pos + 8 + length]
        if ctype == b"IHDR":
            width, height, bitdepth, colortype = struct.unpack(">IIBB", body[:10])
            if bitdepth != 8 or colortype not in (2, 6) or struct.unpack(">B", body[12:13])[0] != 0:
                raise ValueError(f"unsupported png shape in {path}: bitdepth {bitdepth} colortype {colortype}")
        elif ctype == b"IDAT":
            idat += body
        pos += 12 + length
    if width is None or not idat:
        raise ValueError(f"missing IHDR/IDAT in {path}")
    bpp = 4 if colortype == 6 else 3
    stride = width * bpp
    data = zlib.decompress(idat)
    out = bytearray()
    prev = bytearray(stride)
    idx = 0
    for _y in range(height):
        ftype = data[idx]
        idx += 1
        row = bytearray(data[idx:idx + stride])
        idx += stride
        if ftype == 1:      # Sub
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif ftype == 2:    # Up
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif ftype == 3:    # Average
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:    # Paeth
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pred) & 0xFF
        elif ftype != 0:
            raise ValueError(f"bad png filter {ftype} in {path}")
        if bpp == 4:
            for x in range(width):
                out += row[x * 4:x * 4 + 3]
        else:
            out += row
        prev = row
    return width, height, bytes(out)


def _png_stats(path_a, path_b):
    """Per-channel absolute-delta statistics for two PNGs. Returns dict with
    max/mean/p99 per-channel deltas, count and fraction of pixels with any
    channel beyond PIXEL_MAX_CHANNEL_DELTA, byte-identity fast path result, and
    shape agreement. numpy-accelerated when available."""
    ba = open(path_a, "rb").read()
    bb = open(path_b, "rb").read()
    stats = {"byte_identical": ba == bb}
    if ba == bb:
        stats.update({"max_delta": 0, "mean_delta": 0.0, "p99_delta": 0.0,
                      "pixels_beyond": 0, "fraction_beyond": 0.0,
                      "width": None, "height": None, "shape_mismatch": False})
        return stats
    wa, ha, ra = _decode_png_rgb(path_a)
    wb, hb, rb = _decode_png_rgb(path_b)
    stats["width"], stats["height"] = wa, ha
    if (wa, ha) != (wb, hb):
        stats.update({"shape_mismatch": True, "shape_other": [wb, hb],
                      "max_delta": 255, "mean_delta": 255.0, "p99_delta": 255.0,
                      "pixels_beyond": wa * ha, "fraction_beyond": 1.0})
        return stats
    stats["shape_mismatch"] = False
    n = wa * ha
    try:
        import numpy as np
        ia = np.frombuffer(ra, dtype=np.uint8).astype(np.int16).reshape(n, 3)
        ib = np.frombuffer(rb, dtype=np.uint8).astype(np.int16).reshape(n, 3)
        d = np.abs(ia - ib)
        rowmax = d.max(axis=1)
        beyond = int((rowmax > PIXEL_MAX_CHANNEL_DELTA).sum())
        stats.update({
            "max_delta": int(d.max()),
            "mean_delta": float(d.mean()),
            "p99_delta": float(np.percentile(d, 99)),
            "pixels_beyond": beyond,
            "fraction_beyond": beyond / n,
        })
    except ImportError:
        maxd = 0
        total = 0
        beyond = 0
        deltas = []
        for i in range(0, len(ra), 3):
            m = 0
            for c in range(3):
                dd = abs(ra[i + c] - rb[i + c])
                total += dd
                if dd > m:
                    m = dd
            deltas.append(m)
            if m > maxd:
                maxd = m
            if m > PIXEL_MAX_CHANNEL_DELTA:
                beyond += 1
        deltas.sort()
        stats.update({
            "max_delta": maxd,
            "mean_delta": total / (n * 3),
            "p99_delta": deltas[int(n * 0.99)] if n else 0,
            "pixels_beyond": beyond,
            "fraction_beyond": beyond / n,
        })
    return stats


def load_pixel_frames(path):
    """(sorted frame list, per-frame info dict, tolerance dict) from
    pixel_frames.json. Returns ([], {}, {}) when the file is absent — the pixel
    stage then skips with an evidence line rather than failing, keeping the
    verifier usable on suites without pinned frames."""
    if not os.path.exists(path):
        return [], {}, {}
    spec = json.load(open(path))
    frames = sorted(int(f) for f in spec.get("frames", {}))
    return frames, spec.get("frames", {}), spec.get("calibration", {}).get("tolerance", {})


def compare_pixel_captures(workdir, frames, frame_info, evidence, failures):
    """Compare the px-orig/px-rebuilt capture pairs at every pinned frame.
    Populates evidence/failures; returns the per-frame stats list for the
    result json."""
    per_frame = []
    identical_count = 0
    for f in frames:
        pa = os.path.join(workdir, f"px-orig-f{f}.png")
        pb = os.path.join(workdir, f"px-rebuilt-f{f}.png")
        info = frame_info.get(str(f), {})
        label = info.get("label", "")
        entry = {"frame": f, "label": label, "room": info.get("room")}
        missing = [p for p in (pa, pb) if not os.path.exists(p)]
        if missing:
            failures.append(
                f"PIXEL CAPTURE MISSING at frame {f} ({label}): "
                f"{[os.path.basename(m) for m in missing]} — the harness did not write "
                f"the framebuffer capture; capture regressions are gate failures")
            entry["status"] = "missing"
            per_frame.append(entry)
            continue
        try:
            stats = _png_stats(pa, pb)
        except Exception as ex:
            failures.append(f"PIXEL COMPARE HARNESS ERROR at frame {f} ({label}): {ex}")
            entry["status"] = "harness-error"
            per_frame.append(entry)
            continue
        entry.update(stats)
        if stats["byte_identical"]:
            identical_count += 1
            entry["status"] = "identical"
        elif stats["shape_mismatch"]:
            entry["status"] = "diverged"
            failures.append(
                f"PIXEL DIMENSION DIVERGENCE at frame {f} ({label}): "
                f"{stats['width']}x{stats['height']} vs {stats['shape_other'][0]}x{stats['shape_other'][1]}")
        elif (stats["max_delta"] <= PIXEL_MAX_CHANNEL_DELTA
              and stats["fraction_beyond"] <= PIXEL_MAX_CHANGED_FRACTION):
            entry["status"] = "within-tolerance"
        else:
            entry["status"] = "diverged"
            failures.append(
                f"PIXEL DIVERGENCE at frame {f} ({label}, room {info.get('room')}): "
                f"max channel delta {stats['max_delta']}, mean {stats['mean_delta']:.3f}, "
                f"p99 {stats['p99_delta']:.2f}, {stats['pixels_beyond']} pixels "
                f"({stats['fraction_beyond'] * 100:.3f}%) beyond {PIXEL_MAX_CHANNEL_DELTA} "
                f"(tolerance {PIXEL_MAX_CHANGED_FRACTION * 100:.2f}%) — "
                f"captures: px-orig-f{f}.png vs px-rebuilt-f{f}.png")
        per_frame.append(entry)
    n = len(frames)
    diverged = [e for e in per_frame if e["status"] == "diverged"]
    within = [e for e in per_frame if e["status"] == "within-tolerance"]
    if not diverged:
        msg = f"pixel verification: {n}/{n} pinned frames compared"
        if identical_count == n:
            msg += " — ALL byte-identical (rendered output exactly matches across original/rebuilt)"
        else:
            msg += (f" — {identical_count} byte-identical, {len(within)} within tolerance "
                    f"(<=delta {PIXEL_MAX_CHANNEL_DELTA}, <={PIXEL_MAX_CHANGED_FRACTION * 100:.2f}% pixels), none diverged")
        evidence.append(msg)
    return per_frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--original", default=base.DONOR_DIR, help="donor original data.win dir")
    ap.add_argument("--rebuilt", required=True, help="rebuilt data.win dir")
    ap.add_argument("--out", required=True, help="output workdir (MUST be absolute)")
    ap.add_argument("--suite", default=DEFAULT_SUITE, help="playback suite json")
    ap.add_argument("--pixel-frames", default=DEFAULT_PIXEL_FRAMES,
                    help="pinned framebuffer-capture frames json (pixel stage); absent file = stage skipped")
    ap.add_argument("--skip-pixels", action="store_true",
                    help="skip the framebuffer pixel comparison stage")
    ap.add_argument("--chain", default=DEFAULT_CHAIN,
                    help="multi-boot chain spec json (demon-court coverage, phase 1.5 WS1)")
    ap.add_argument("--skip-chain", action="store_true",
                    help="skip the multi-boot chain verification stage")
    args = ap.parse_args()

    if not os.path.isabs(args.out):
        print("HARNESS ERROR: --out must be absolute (the runner resolves the dump path "
              "against the game dir; a relative --out silently loses the state dumps)",
              file=sys.stderr)
        return 2
    workdir = args.out
    os.makedirs(workdir, exist_ok=True)

    for path, what in [(base.BUTTERSCOTCH, "butterscotch binary"),
                       (args.suite, "playback suite"),
                       (os.path.join(args.original, "data.win"), "original data.win"),
                       (os.path.join(args.rebuilt, "data.win"), "rebuilt data.win")]:
        if not os.path.exists(path):
            print(f"HARNESS ERROR: missing {what}: {path}", file=sys.stderr)
            return 2

    try:
        verified = base.verify_donor_sha256(os.path.abspath(args.original))
        print(f"donor sha256 verified: {', '.join(verified)}")
    except Exception as ex:
        print(f"HARNESS ERROR: donor verification failed: {ex}", file=sys.stderr)
        return 2

    runner_inputs, meta = strip_meta(args.suite, workdir)
    exit_frame = int(meta.get("exit_frame", 5800))
    dump_frame = int(meta.get("dump_frame", exit_frame - 1))
    seed = int(meta.get("seed", 1337))

    # --- pixel stage setup (phase 2): pinned capture frames ---
    pixel_frames = []
    pixel_frame_info = {}
    if not args.skip_pixels:
        pixel_frames, pixel_frame_info, _tol = load_pixel_frames(args.pixel_frames)
        # never capture past the end of the run — a frame beyond exit_frame
        # would silently never land and be reported as a missing capture
        pixel_frames = [f for f in pixel_frames if f <= exit_frame]

    print(f"running playbacks in parallel: original + rebuilt (exit frame {exit_frame}, seed {seed}) ...", flush=True)
    t0 = time.time()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_o = pool.submit(run_playback, args.original, "orig", workdir, runner_inputs, exit_frame, dump_frame, seed,
                            capture_frames=pixel_frames or None)
        fut_r = pool.submit(run_playback, args.rebuilt, "rebuilt", workdir, runner_inputs, exit_frame, dump_frame, seed,
                            capture_frames=pixel_frames or None)
        log_orig, dump_orig, save_orig, rc_orig = fut_o.result()
        log_reb, dump_reb, save_reb, rc_reb = fut_r.result()
    print(f"  both done in {time.time() - t0:.1f}s (rc orig={rc_orig}, rebuilt={rc_reb})")

    parsed = {
        "orig": base.parse_log(log_orig),
        "rebuilt": base.parse_log(log_reb),
    }

    failures = []
    evidence = []
    harness_masks = []

    # --- room sequence ---
    seq_o = [(a, b) for _, a, b in parsed["orig"]["transitions"]]
    seq_r = [(a, b) for _, a, b in parsed["rebuilt"]["transitions"]]
    if seq_o != seq_r:
        failures.append(
            f"ROOM SEQUENCE DIVERGENCE: original {len(seq_o)} transitions vs rebuilt {len(seq_r)}\n"
            f"  orig:    {seq_o[:8]}\n  rebuilt: {seq_r[:8]}"
        )
    else:
        evidence.append(f"room sequence identical: {len(seq_o)} transitions")

    # --- runtime errors ---
    if parsed["rebuilt"]["errors"]:
        failures.append(f"RUNTIME ERRORS IN REBUILT: {parsed['rebuilt']['errors'][:5]}")
    if parsed["orig"]["errors"]:
        failures.append(f"RUNTIME ERRORS IN ORIGINAL (baseline broken): {parsed['orig']['errors'][:5]}")
    if not parsed["rebuilt"]["errors"] and not parsed["orig"]["errors"]:
        evidence.append("zero runtime errors in both runs")

    # --- completion ---
    for side in ("orig", "rebuilt"):
        p = parsed[side]
        if not p["completed"]:
            failures.append(f"{side}: did not reach exit frame {exit_frame}")
        if not p["clean_exit"]:
            failures.append(f"{side}: no clean-exit marker (crash or hang)")
    if parsed["orig"]["completed"] and parsed["rebuilt"]["completed"]:
        evidence.append(f"both runs completed full {exit_frame}-frame budget cleanly")

    # --- per-room frame counts ---
    segs_o = parsed["orig"]["segments"]
    segs_r = parsed["rebuilt"]["segments"]
    if len(segs_o) == len(segs_r):
        drifted = [(s["room"], s["frames"], r["frames"])
                   for s, r in zip(segs_o, segs_r) if s["frames"] != r["frames"]]
        hard_drift = [(room, a, b) for room, a, b in drifted if abs(a - b) > 1]
        if hard_drift:
            failures.append(f"PER-ROOM FRAME COUNT DIVERGENCE beyond +-1 jitter: {hard_drift[:8]}")
        elif drifted:
            evidence.append(f"per-room frame counts within +-1 log-jitter tolerance "
                            f"({len(drifted)} segments jittered)")
        else:
            evidence.append(f"per-room frame counts identical across {len(segs_o)} room segments")
    else:
        failures.append(f"room segment count differs: {len(segs_o)} vs {len(segs_r)}")

    # --- end-of-suite frame dump comparison ---
    missing_dumps = [p for p in (dump_orig, dump_reb) if not os.path.exists(p)]
    if missing_dumps:
        failures.append(f"FRAME DUMPS MISSING (state comparison impossible): {missing_dumps}")
    else:
        orig_blob = os.path.join(args.original, "data.win")
        reb_blob = os.path.join(args.rebuilt, "data.win")
        status, summary, dump_masks = compare_dumps_crossgen(
            dump_orig, dump_reb, orig_blob, reb_blob)
        harness_masks.extend(dump_masks)
        if status == "identical":
            evidence.append(f"frame-{dump_frame} full-state dumps identical after method-ref normalization")
        elif status == "masked":
            evidence.append(
                f"frame-{dump_frame} full-state dumps identical modulo {len(dump_masks)} "
                f"documented cross-generation harness-artifact masks (enumerated in "
                f"result json harness_masks — every masked cell carries instance/cell/"
                f"values/justification; no genuine divergence)")
        elif status == "diverged":
            failures.append(f"FRAME DUMP DIVERGENCE at frame {dump_frame}:\n{summary}")
        else:
            failures.append(f"frame dump comparison indeterminate: {summary}")

    # --- save-write-verify cycle ---
    fo = verify_save(save_orig, "orig", evidence, failures)
    fr = verify_save(save_reb, "rebuilt", evidence, failures)
    if fo.get("masked_text") and fr.get("masked_text"):
        if fo["masked_text"] == fr["masked_text"]:
            evidence.append("save.vs identical across original/rebuilt (wall-clock playtime cell masked)")
        else:
            la = fo["masked_text"].splitlines()
            lb = fr["masked_text"].splitlines()
            diffs = []
            for x, y in zip(la, lb):
                if x != y:
                    diffs.append(f"  {x.split('=')[0]}: {x[:60]}... vs {y[:60]}...")
            if len(la) != len(lb):
                diffs.append(f"  line count differs: {len(la)} vs {len(lb)}")
            failures.append("SAVE DIVERGENCE original vs rebuilt (beyond volatile playtime):\n"
                            + "\n".join(diffs[:8]))
        # backups are pure copies of prior save states — byte-exact comparison
        for backup in ("save_backup_1.vs", "save_backup_2.vs"):
            pa = os.path.join(save_orig, backup)
            pb = os.path.join(save_reb, backup)
            if os.path.exists(pa) and os.path.exists(pb):
                ba = mask_volatile(open(pa, encoding="utf-8", errors="replace").read())
                bb = mask_volatile(open(pb, encoding="utf-8", errors="replace").read())
                if ba != bb:
                    failures.append(f"SAVE BACKUP DIVERGENCE: {backup} differs original vs rebuilt")
        sa_path = os.path.join(save_orig, "settings.vs")
        sb_path = os.path.join(save_reb, "settings.vs")
        if os.path.exists(sa_path) and os.path.exists(sb_path):
            if open(sa_path, "rb").read() == open(sb_path, "rb").read():
                evidence.append("settings.vs byte-identical across original/rebuilt")
            else:
                failures.append("SETTINGS DIVERGENCE: settings.vs differs original vs rebuilt")

    # --- pixel comparison stage (phase 2) ---
    # Rendered-output verification at the pinned frames. The captures are
    # already on disk from the playbacks themselves — this stage is pure
    # comparison. Divergence here means the rendered frame differs even though
    # logical state may be identical (shader/blend/atlas/draw-order class bugs).
    pixel_stage = None
    if args.skip_pixels:
        evidence.append("pixel verification: skipped (--skip-pixels)")
    elif not pixel_frames:
        evidence.append("pixel verification: no pinned frames (pixel_frames.json absent or empty) — stage inactive")
    else:
        pixel_per_frame = compare_pixel_captures(workdir, pixel_frames, pixel_frame_info, evidence, failures)
        pixel_stage = {
            "frames": pixel_per_frame,
            "tolerance": {
                "max_channel_delta": PIXEL_MAX_CHANNEL_DELTA,
                "max_changed_pixel_fraction": PIXEL_MAX_CHANGED_FRACTION,
                "calibration": "zero self-noise measured 2026-11-30 (30/30 full-suite frames byte-identical "
                               "across back-to-back same-binary runs) — tolerance is insurance only",
            },
        }

    # --- multi-boot chain stage (phase 1.5 WS1): demon-court coverage ---
    # Sequential per-side harness runs sharing one save folder each; per-boot
    # and final-state comparison. Additive to the single-run verification
    # above — everything before this line is untouched.
    chain_stage = None
    if args.skip_chain:
        evidence.append("multi-boot chain verification: skipped (--skip-chain)")
    else:
        # comma-separated multi-spec: each chain runs its own isolated save lineage
        # (phase 1.5 — demoncourt accusation math must never see deathsave's counters)
        chain_specs = [c.strip() for c in args.chain.split(",") if c.strip()]
        chain_specs = [c if os.path.isabs(c) else os.path.join(os.getcwd(), c) for c in chain_specs]
        chain_stages = []
        any_spec = False
        for chain_path in chain_specs:
            if not os.path.exists(chain_path):
                evidence.append(f"multi-boot chain verification: no spec at {chain_path} — stage inactive")
                continue
            any_spec = True
            stage = run_chain(chain_path, args.original, args.rebuilt,
                              workdir, evidence, failures, harness_masks)
            if stage is not None:
                chain_stages.append(stage)
        if any_spec:
            chain_stage = chain_stages[0] if len(chain_stages) == 1 else {"multi": chain_stages}
        else:
            evidence.append("multi-boot chain verification: no specs found — stage inactive")

    verdict = compute_verdict(failures, len(harness_masks))
    results = {
        "verdict": verdict,
        "exit_frame": exit_frame,
        "seed": seed,
        "suite": os.path.abspath(args.suite),
        "evidence": evidence,
        "failures": failures,
        "harness_masks": harness_masks,
        "pixel_stage": pixel_stage,
        "chain_stage": chain_stage,
        "orig": {
            "transitions": len(seq_o),
            "segments": parsed["orig"]["segments"],
            "errors": parsed["orig"]["errors"],
            "completed": parsed["orig"]["completed"],
            "save_facts": {k: v for k, v in (fo or {}).items() if k != "masked_text"},
        },
        "rebuilt": {
            "transitions": len(seq_r),
            "segments": parsed["rebuilt"]["segments"],
            "errors": parsed["rebuilt"]["errors"],
            "completed": parsed["rebuilt"]["completed"],
            "save_facts": {k: v for k, v in (fr or {}).items() if k != "masked_text"},
        },
    }
    out_path = os.path.join(workdir, "playback-diff-result.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\n=== PLAYBACK DIFF: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    if harness_masks:
        print(f"  harness-artifact masks ({len(harness_masks)} documented cells — see result json):")
        for m in harness_masks[:12]:
            print(f"  ~ instance {m['instance']} ({m['object']}) {m['cell']}: "
                  f"{m['original_value']!r} vs {m['rebuilt_value']!r}")
        if len(harness_masks) > 12:
            print(f"  ~ ... and {len(harness_masks) - 12} more")
    for f_ in failures:
        print(f"  - {f_}")
    print(f"result json: {out_path}")
    return 0 if verdict in ("PASS", "PASS_WITH_MASKS") else 1


if __name__ == "__main__":
    sys.exit(main())
