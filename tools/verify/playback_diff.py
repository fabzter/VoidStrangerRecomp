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

# Pixel-stage tolerance (phase 2, calibrated 2026-11-30): observed self-noise is
# EXACTLY ZERO (30/30 frames byte-identical across two back-to-back same-binary
# full-suite runs, 8.7M pixels compared). These bounds exist purely as insurance
# against host/driver nondeterminism never observed here — a genuine regression
# on the 4-shade grayscale palette shifts pixel populations by >=64 intensity
# steps, and even ONE corrupted 16x16 sprite at 3x scale is 0.79% of a frame —
# 79x the 0.01% bound. See tools/verify/pixel_frames.json.
PIXEL_MAX_CHANNEL_DELTA = 8
PIXEL_MAX_CHANGED_FRACTION = 0.0001

# Wall-clock volatile cells, empirically pinned 2026-11-28 by running the SAME
# binary with the SAME inputs four times and unioning every byte that EVER
# differs (out/verify-probe/ctrl-v-*): three accumulator/timer cells in the
# hex-encoded save payloads flip run-to-run even with identical behavior
# (frame dumps of the same runs compare identical after normalization):
#   Player Info hex [180,196): the playtime accumulator double (~95s at frame
#     5800 — seconds-resolution wall clock)
#   Player Info hex end-relative [-1080,-1060): a fine-resolution wall-clock
#     timestamp double (ms-resolution: even frame-identical runs land on different
#     quantized values)
#   Player Info hex end-relative [-1104,-1088) (added 2026-11-28): the base
#     wall-clock timestamp double the fine cell derives from — wrongly pinned as
#     input-deterministic in the original experiment (sampling error; see
#     VOLATILE_MASKS comments). End-relative because the grid grows mid-payload:
#     save.vs (1810 hex) vs backups (1794 hex) place these 16 positions apart.
#   Rcrds hex [182,194): ds_rcrds[1] — a wall-clock counter that was 10 vs 11
#     across frame-identical same-binary runs
# Everything else in the save — including push counters in the same Player Info
# grid — is input-deterministic and compared exactly. Masking is per-key,
# per-hex-window; a behavioral diff anywhere else still fails the gate.
VOLATILE_MASKS = {
    # Wall-clock volatile cells, pinned empirically (see docs/verification-loop.md).
    # Each window is (lo, hi, anchor): anchor "start" = absolute hex position in the
    # payload, anchor "end" = hex position measured back from the END of the payload.
    # The grid grows mid-payload as progress flags append cells, so anything after
    # the insertion point is only stable end-relative — in particular save.vs and
    # the backup rotation carry different-length payloads (1810 vs 1794 hex) and
    # absolute masks silently miss there.
    #   Player Info [180,196)start  playtime accumulator double
    #   Player Info [200,208)start  persisted whole-seconds playtime scalar — co-varies
    #                               exactly with obj_inventory str_secs (4/5 divergence
    #                               under CPU contention; consistent across all five
    #                               identical-input control pairs incl. playtimes
    #                               differing by 14s)
    #   Player Info [-1104,-1088)end wall-clock TIMESTAMP double (days since 1899-12-30 —
    #                               decode proven: identical-input runs write values
    #                               quantized to exactly 1/86400 = one second). The T7
    #                               pinning called the neighboring timer "input-
    #                               deterministic" on 4 control runs that all landed in
    #                               the same wall-clock second — sampling error,
    #                               disproven 2026-11-28 (out/verify/20261128-014748):
    #                               parallel orig/rebuilt runs straddling a second
    #                               boundary write timestamps differing by exactly
    #                               1/86400 while frame dumps compare bit-identical.
    #                               Full double masked.
    #   Player Info [-1080,-1060)end the derived fine-resolution timestamp double
    #                               (ts2 = ts1 + ~8e-5 days; same wall-clock class)
    #                               including its leading zero bytes.
    #   Rcrds      [182,194)start   ds_rcrds[1] wall-clock counter (10 vs 11 across
    #                               frame-identical control runs)
    "Player Info": [(180, 196, "start"), (200, 208, "start"),
                    (-1104, -1088, "end"), (-1080, -1060, "end")],
    "Rcrds": [(182, 194, "start")],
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
                 capture_frames=None):
    """Run butterscotch input playback headless (absolute-path safe).

    capture_frames: optional sorted list of frame numbers at which the harness
    captures the rendered framebuffer to PNG (observation only — upstream
    --screenshot/--screenshot-at-frame, hook sits post-Runner_drawGUI pre-present
    in loop.c; costs one glReadPixels each, no effect on game state)."""
    datawin_dir = os.path.abspath(datawin_dir)
    save_dir = tempfile.mkdtemp(prefix=f"bt-save-{label}-", dir=workdir)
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
