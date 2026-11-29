#!/usr/bin/env python3
"""final-fixwave I1 — artifact-aware frame-dump comparison tests.

Pins the cross-generation harness-artifact masking contract of
playback_diff.compare_dumps_crossgen() and the PASS_WITH_MASKS verdict shape:

  detection:
    (d1) a pre-2024.14 blob (AGRP entry pointers 4 apart — no path field)
         detects as NOT >=2024.14;
    (d2) a >=2024.14 blob (AGRP entry pointers 8 apart — name+path pair)
         detects as >=2024.14;
    (d3) indeterminate input (not a FORM file / no AGRP chunk) detects as
         None — masks stay inactive (fail closed);

  depth masks (butterscotch runner.c gate: blobs >=2024.14 NEVER read room
  layer depth — inst->depth stays 0 for instances whose depth is never
  written at runtime):
    (m1) cross-generation depth divergence (old-gen side nonzero, new-gen
         side exactly 0) is a documented harness-artifact MASK;
    (m2) the mask does NOT fire when the new-gen side is nonzero — a real
         runtime-write difference is a genuine divergence => diverged;
    (m3) the mask does NOT fire when the old-gen side is 0 and the new-gen
         side nonzero — a nonzero depth appeared on the new side, unexplainable
         by the gate => genuine divergence;
    (m4) masks NEVER fire when both blobs are the same generation — same-gen
         depth divergence is a genuine bug;
    (m5) masks NEVER fire when generation detection is indeterminate;

  obj_menu string_width-derived scroll cells (tree/gml/gml_Object_obj_menu_
  Create_0.gml lines 24-25/116-117 + Step_0 lines 472-477/505-511 — every one
  of the pinned keys is provably derived from string_width() of a CSV string;
  the font artifact is byte-exact, the measurement is harness-side
  generation-dependent):
    (s1) scroll-width divergence on obj_menu with the FEEDING STRING equal
         is a mask cross-generation;
    (s2) scroll-width divergence is NEVER masked when the feeding string
         cell itself diverges — that is a genuine content divergence;
    (s3) the same keys on any object OTHER than obj_menu are never masked;
    (s4) a non-pinned obj_menu selfVariable is never masked;
    (s5) scroll masks never fire same-generation;

  general:
    (g1) identical dumps compare clean — zero masks, verdict PASS;
    (g2) a genuine divergence anywhere non-maskable (sprite index, tile cell,
         instance present on one side only) => diverged with zero masks;
    (g3) only-in-original / only-in-rebuilt instances are genuine divergence;
    (g4) masked and genuine divergences can coexist: genuine wins => diverged,
         masks still reported (evidence, not suppression);

  verdict shape (compute_verdict):
    (v1) zero failures + zero masks => PASS;
    (v2) zero failures + nonzero masks => PASS_WITH_MASKS;
    (v3) any failure => FAIL regardless of masks;

  schema (ide_extract.validate_result):
    (c1) PASS_WITH_MASKS with a non-empty harness_masks list validates;
    (c2) PASS_WITH_MASKS with empty/missing harness_masks is rejected;
    (c3) PASS with a NON-empty harness_masks is rejected — verdict/mask
         consistency is pinned both ways;
    (c4) a harness_masks entry missing a required key is rejected;
    (c5) legacy verdict strings outside the enum still rejected.

Plain-python asserts run as a script (repo test conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_playback_masks.py
"""

import json
import os
import struct
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "verify"))
sys.path.insert(0, os.path.join(REPO, "tools", "tests"))

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_playback_masks:")

# ----------------------------------------------------------------------
# fixture builders
# ----------------------------------------------------------------------

def make_blob(path, agrp_diff):
    """Minimal synthetic data.win-shaped IFF FORM: FORM header + a GEN8 stub
    + an AGRP chunk whose first two entry pointers are `agrp_diff` apart.
    agrp_diff=4 is the pre-2024.14 shape (name only per entry); 8 is the
    >=2024.14 shape (name+path per entry) — butterscotch src/data_win.c
    parseAGRP lines 725-755."""
    body = bytearray()
    # GEN8 chunk: minimal — detection only needs the chunk to exist
    gen8 = b"\x00" * 64
    body += b"GEN8" + struct.pack("<I", len(gen8)) + gen8
    # AGRP: pointer table [count=3, p0, p0+diff, p0+2*diff] then entries.
    # Pointers are ABSOLUTE file offsets in the GM IFF layout.
    count = 3
    table_len = 4 + 4 * count
    # chunk starts after FORM(8) + GEN8 record; compute once assembled
    # — simpler: entries right after the table, offsets relative to file
    # start. We assemble the full file then backpatch.
    agrp_pos = 8 + 8 + len(gen8)
    entries_abs = []
    cursor = agrp_pos + 8 + table_len
    for i in range(count):
        entries_abs.append(cursor)
        # entry content: one string-pointer (4 bytes) for pre-2024.14 shape,
        # two for the >= shape — size must match agrp_diff so consecutive
        # entries land exactly agrp_diff apart
        entry_len = agrp_diff
        cursor += entry_len
    table = struct.pack("<I", count) + b"".join(struct.pack("<I", p) for p in entries_abs)
    entries = b""
    for i in range(count):
        # a null string-pointer reads as nullptr in butterscotch — fine for
        # detection, which only measures pointer distances
        entries += b"\x00" * agrp_diff
    agrp = table + entries
    body += b"AGRP" + struct.pack("<I", len(agrp)) + agrp
    blob = b"FORM" + struct.pack("<I", len(body)) + bytes(body)
    with open(path, "wb") as f:
        f.write(blob)
    return path


def inst(iid, obj, depth, selfvars=None):
    return {
        "instanceId": iid,
        "objectName": obj,
        "objectIndex": 1,
        "x": 0, "y": 0, "depth": depth,
        "sprite": {"name": "spr_x", "index": 0, "imageIndex": 0, "imageSpeed": 1},
        "scale": {"x": 1, "y": 1},
        "angle": 0, "alpha": 1, "blend": 16777215,
        "visible": True, "active": True, "solid": False, "persistent": False,
        "alarms": {},
        "selfVariables": dict(selfvars or {}),
    }


def make_dump(instances, frame=5799, room=19):
    return {
        "frame": frame,
        "room": room,
        "instances": instances,
        "tiles": [],
        "globalVariables": {"score": 3},
    }


def write_json(path, obj):
    with open(path, "w") as f:
        json.dump(obj, f)
    return path


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------

def main():
    import playback_diff
    import ide_extract

    tmp = tempfile.mkdtemp(prefix="playback-masks-test-")
    old_blob = make_blob(os.path.join(tmp, "old.win"), 4)
    new_blob = make_blob(os.path.join(tmp, "new.win"), 8)
    junk_blob = os.path.join(tmp, "junk.win")
    with open(junk_blob, "wb") as f:
        f.write(b"NOPE" + b"\x00" * 64)

    # --- detection ---
    det_old = playback_diff.detect_gen202414(old_blob)
    det_new = playback_diff.detect_gen202414(new_blob)
    det_junk = playback_diff.detect_gen202414(junk_blob)
    check(det_old is False,
          "(d1) pre-2024.14 blob shape (AGRP diff 4) detects as False (got %r)" % det_old)
    check(det_new is True,
          "(d2) >=2024.14 blob shape (AGRP diff 8) detects as True (got %r)" % det_new)
    check(det_junk is None,
          "(d3) non-FORM input detects as None — indeterminate, masks inactive (got %r)" % det_junk)

    # real-blob cross-check when the artifacts are present (conditional —
    # out/ paths are machine-local)
    real_orig = os.path.join(REPO, "original", "data.win")
    if os.path.isfile(real_orig):
        check(playback_diff.detect_gen202414(real_orig) is False,
              "(d1b) the pinned donor original detects as pre-2024.14")

    def compare(orig_insts, reb_insts, orig_gen_blob=old_blob, reb_gen_blob=new_blob,
                extra_orig=None, extra_reb=None):
        do = make_dump(orig_insts, **(extra_orig or {}))
        dr = make_dump(reb_insts, **(extra_reb or {}))
        po = write_json(os.path.join(tmp, "d-orig.json"), do)
        pr = write_json(os.path.join(tmp, "d-reb.json"), dr)
        return playback_diff.compare_dumps_crossgen(po, pr, orig_gen_blob, reb_gen_blob)

    base_reb = [inst(100001, "obj_camera", 200), inst(100002, "obj_floor", 400)]
    base_old = [inst(100001, "obj_camera", 200), inst(100002, "obj_floor", 400)]

    # --- g1: identical dumps ---
    status, summary, masks = compare(base_old, base_reb)
    check(status == "identical" and masks == [],
          "(g1) identical dumps compare clean with zero masks (got %r)" % status)

    # --- m1: cross-generation depth divergence with new-side 0 => mask ---
    o = [inst(100001, "obj_camera", 200)]
    r = [inst(100001, "obj_camera", 0)]
    status, summary, masks = compare(o, r)
    check(status == "masked" and len(masks) == 1 and masks[0]["cell"] == "depth",
          "(m1) cross-generation depth old!=0/new==0 is a documented mask "
          "(got %r, %d masks)" % (status, len(masks)))
    if masks:
        check(masks[0]["instance"] == 100001 and masks[0]["justification"],
              "(m1b) mask entry carries instance id + justification")

    # --- m2: new-gen side nonzero => genuine ---
    o = [inst(100001, "obj_camera", 200)]
    r = [inst(100001, "obj_camera", 150)]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(m2) new-side nonzero depth difference is genuine divergence, not a mask "
          "(got %r)" % status)

    # --- m3: old 0 / new nonzero => genuine ---
    o = [inst(100001, "obj_camera", 0)]
    r = [inst(100001, "obj_camera", 200)]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(m3) old==0/new!=0 depth divergence is genuine (got %r)" % status)

    # --- m4: same generation never masks ---
    o = [inst(100001, "obj_camera", 200)]
    r = [inst(100001, "obj_camera", 0)]
    status, summary, masks = compare(o, r, orig_gen_blob=old_blob, reb_gen_blob=old_blob)
    check(status == "diverged" and masks == [],
          "(m4) same-generation (old/old) depth divergence is genuine (got %r)" % status)
    status, summary, masks = compare(o, r, orig_gen_blob=new_blob, reb_gen_blob=new_blob)
    check(status == "diverged" and masks == [],
          "(m4b) same-generation (new/new) depth divergence is genuine (got %r)" % status)

    # --- m5: indeterminate generation never masks ---
    status, summary, masks = compare(o, r, orig_gen_blob=junk_blob, reb_gen_blob=new_blob)
    check(status == "diverged" and masks == [],
          "(m5) indeterminate generation detection keeps masks inactive (got %r)" % status)

    # --- s1: obj_menu scroll width divergence, feeding string equal => mask ---
    menu_vars_o = {"ctrl_string": "PRESS ANY KEY", "ctrl_scroll_add": 248,
                   "ctrl_scroll_half": 124, "ctrl_scroll_x": -220}
    menu_vars_r = {"ctrl_string": "PRESS ANY KEY", "ctrl_scroll_add": 264,
                   "ctrl_scroll_half": 132, "ctrl_scroll_x": -220}
    o = [inst(100009, "obj_menu", 0, menu_vars_o)]
    r = [inst(100009, "obj_menu", 0, menu_vars_r)]
    status, summary, masks = compare(o, r)
    masked_cells = sorted(m["cell"] for m in masks)
    check(status == "masked" and masked_cells == ["selfVariables.ctrl_scroll_add",
                                                  "selfVariables.ctrl_scroll_half"],
          "(s1) obj_menu scroll-width divergence with equal feeding string masks "
          "(got %r, cells %s)" % (status, masked_cells))

    # --- s2: feeding string diverges => genuine, no scroll mask ---
    menu_vars_r2 = dict(menu_vars_r, ctrl_string="PRESS ENTER")
    o = [inst(100009, "obj_menu", 0, menu_vars_o)]
    r = [inst(100009, "obj_menu", 0, menu_vars_r2)]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(s2) scroll widths never mask when the feeding string diverges "
          "(genuine content divergence) (got %r, %d masks)" % (status, len(masks)))

    # --- s3: same keys on a non-menu object never mask ---
    o = [inst(100010, "obj_hud", 0, menu_vars_o)]
    r = [inst(100010, "obj_hud", 0, menu_vars_r)]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(s3) scroll-shaped keys on obj_hud are never masked (got %r)" % status)

    # --- s4: non-pinned obj_menu selfVariable never masks ---
    o = [inst(100009, "obj_menu", 0, {"ctrl_string": "X", "page": 1})]
    r = [inst(100009, "obj_menu", 0, {"ctrl_string": "X", "page": 2})]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(s4) non-pinned obj_menu selfVariable divergence is genuine (got %r)" % status)

    # --- s5: scroll masks never fire same-generation ---
    o = [inst(100009, "obj_menu", 0, menu_vars_o)]
    r = [inst(100009, "obj_menu", 0, menu_vars_r)]
    status, summary, masks = compare(o, r, orig_gen_blob=old_blob, reb_gen_blob=old_blob)
    check(status == "diverged" and masks == [],
          "(s5) scroll masks inactive same-generation (got %r)" % status)

    # --- g2/g3: genuine divergence shapes ---
    o = [inst(100001, "obj_camera", 200)]
    r = [inst(100001, "obj_camera", 200)]
    r[0]["sprite"]["index"] = 7
    status, summary, masks = compare(o, r)
    check(status == "diverged" and masks == [],
          "(g2) sprite-index divergence is genuine (got %r)" % status)

    o = [inst(100001, "obj_camera", 200), inst(100002, "obj_floor", 400)]
    r = [inst(100001, "obj_camera", 200)]
    status, summary, masks = compare(o, r)
    check(status == "diverged" and "only-in-original" in summary,
          "(g3) instance present only in original is genuine divergence (got %r)" % status)

    # tile divergence genuine
    po = write_json(os.path.join(tmp, "dt-orig.json"),
                    {"frame": 1, "room": 1, "instances": [], "tiles": [{"t": 1}], "globalVariables": {}})
    pr = write_json(os.path.join(tmp, "dt-reb.json"),
                    {"frame": 1, "room": 1, "instances": [], "tiles": [{"t": 2}], "globalVariables": {}})
    status, summary, masks = playback_diff.compare_dumps_crossgen(po, pr, old_blob, new_blob)
    check(status == "diverged" and masks == [],
          "(g2b) tile divergence is genuine (got %r)" % status)

    # --- g4: masks + genuine divergence coexist => diverged, masks still reported ---
    o = [inst(100001, "obj_camera", 200), inst(100009, "obj_menu", 0, menu_vars_o)]
    r = [inst(100001, "obj_camera", 0), inst(100009, "obj_menu", 0, menu_vars_r)]
    o[0]["x"] = 5  # genuine x divergence on the same instance
    r[0]["x"] = 6
    status, summary, masks = compare(o, r)
    check(status == "diverged" and len(masks) >= 1,
          "(g4) genuine divergence wins over masks; masks still enumerated as evidence "
          "(got %r, %d masks)" % (status, len(masks)))

    # --- compute_verdict ---
    check(playback_diff.compute_verdict([], 0) == "PASS",
          "(v1) zero failures + zero masks => PASS")
    check(playback_diff.compute_verdict([], 3) == "PASS_WITH_MASKS",
          "(v2) zero failures + nonzero masks => PASS_WITH_MASKS")
    check(playback_diff.compute_verdict(["x"], 3) == "FAIL",
          "(v3) any failure => FAIL even with masks")

    # --- schema: PASS_WITH_MASKS consistency ---
    good = {
        "verdict": "PASS_WITH_MASKS",
        "exit_frame": 5800,
        "seed": 1337,
        "suite": "/x/suite.json",
        "evidence": ["a"],
        "failures": [],
        "harness_masks": [{"cell": "depth", "instance": 100001, "object": "obj_camera",
                           "original_value": 200, "rebuilt_value": 0,
                           "justification": "harness artifact"}],
        "orig": {"transitions": 21, "segments": [], "errors": [], "completed": True,
                 "save_facts": {"save_present": True}},
        "rebuilt": {"transitions": 21, "segments": [], "errors": [], "completed": True,
                    "save_facts": {"save_present": True}},
    }
    gp = write_json(os.path.join(tmp, "schema-good.json"), good)
    ok, problems = ide_extract.validate_result(gp)
    check(ok is True and problems == [],
          "(c1) PASS_WITH_MASKS + non-empty harness_masks validates (got %r)" % problems)

    import copy
    bad1 = copy.deepcopy(good)
    bad1["harness_masks"] = []
    bp = write_json(os.path.join(tmp, "schema-bad1.json"), bad1)
    ok, problems = ide_extract.validate_result(bp)
    check(ok is False,
          "(c2) PASS_WITH_MASKS + empty harness_masks rejected")

    bad2 = copy.deepcopy(good)
    bad2["verdict"] = "PASS"
    bp = write_json(os.path.join(tmp, "schema-bad2.json"), bad2)
    ok, problems = ide_extract.validate_result(bp)
    check(ok is False,
          "(c3) PASS + non-empty harness_masks rejected (consistency both ways)")

    bad3 = copy.deepcopy(good)
    bad3["harness_masks"] = [{"cell": "depth"}]  # missing required keys
    bp = write_json(os.path.join(tmp, "schema-bad3.json"), bad3)
    ok, problems = ide_extract.validate_result(bp)
    check(ok is False,
          "(c4) harness_masks entry missing required keys rejected")

    bad4 = copy.deepcopy(good)
    bad4["verdict"] = "MAYBE"
    bp = write_json(os.path.join(tmp, "schema-bad4.json"), bad4)
    ok, problems = ide_extract.validate_result(bp)
    check(ok is False,
          "(c5) verdict outside the enum still rejected")

    print()
    if failures:
        print("FAILED: %d check(s)" % len(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
