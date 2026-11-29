#!/usr/bin/env python3
"""F1 yypgen texgroups test — texture group restoration.

Verifies tools/yypgen/texgroups.py + its integration into generate.build():
  (A) truth extraction: tree/project.json textureGroups parses into the 12
      donor groups; the authored set excludes the compiler-synthesized
      fallback (__YY__0fallbacktexture.png_YYG_AUTO_GEN_TEX_GROUP_NAME_) and
      covers exactly the 11 authored names the original carries
      (Cutscenes/Dreams/Effects/Enemies/LDreams/Menus/NPCs/Obstacles/Player/
      Test/Trailers);
  (B) .yyp TextureGroups: after generate.build() the project file declares
      exactly the 11 authored groups + an empty 'Default' (kept as the
      original project's IDE-mandatory empty default — the compiler drops it
      or the comparator will say otherwise), each entry in the modern
      GMTextureGroup key shape ($GMTextureGroup/%Name/resourceVersion 2.0,
      the key set mirrored from the scaffold's compile-proven entry);
  (C) sprite assignments: EVERY sprite .yy in the generated project carries
      textureGroupId whose name equals the tree meta.json textureGroup for
      that sprite (all 2860 — scaffold sprites; the 13 tileset backing
      sprites are checked in (D));
  (D) tileset + backing sprite + font assignments: every tileset .yy, its
      backing sprite .yy, and every font .yy carries the group the donor TGIN
      assigns it (tree/project.json textureGroups membership);
  (E) residue sweep: ZERO remaining textureGroupId references to Default
      outside the (empty) Default group itself — a sprite/font/tileset still
      pointing at Default is an unassigned asset, loud;
  (F) report + loudness: generate report carries texgroup stats and zero
      unmapped entries; a sprite whose tree meta lacks a group lands in
      unmapped, never silently defaults.

Plain-python asserts run as a script (test_yypgen_tiles.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_texgroups.py

NOTE: the integration half (C-F) regenerates into a scratch outdir via
generate.build(outdir=YYP) — NEVER the shared repo yyp/ (final-fixwave M3).
"""

import json
import os
import re
import sys
import shutil
import atexit
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

TREE = os.path.join(REPO, "tree")
YYP = tempfile.mkdtemp(prefix="yypgen-texgroups-test-")


def _cleanup_scratch_yyp():
    if os.environ.get("YYPGEN_TEST_KEEP"):
        print("scratch yyp outdir kept: " + YYP)
        return
    shutil.rmtree(YYP, ignore_errors=True)


atexit.register(_cleanup_scratch_yyp)

AUTHORED_GROUPS = ["Cutscenes", "Dreams", "Effects", "Enemies", "LDreams",
                   "Menus", "NPCs", "Obstacles", "Player", "Test", "Trailers"]
FALLBACK_NAME = "__YY__0fallbacktexture.png_YYG_AUTO_GEN_TEX_GROUP_NAME_"


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def main():
    failures = []
    evidence = []

    def ok(msg):
        evidence.append("ok   - " + msg)

    def bad(msg):
        failures.append(msg)
        evidence.append("FAIL - " + msg)

    def check(cond, msg):
        if cond:
            ok(msg)
        else:
            bad(msg)

    try:
        import texgroups
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/texgroups.py: %s" % exc)
        return 1

    # ==================================================================
    # A. truth extraction
    # ==================================================================
    truth = texgroups.load_group_truth(TREE)
    names = sorted(truth)
    check(sorted(AUTHORED_GROUPS) == names,
          "A1: authored truth names exact (got %s)" % names)
    check(FALLBACK_NAME not in truth,
          "A2: compiler-synthesized fallback excluded from authored truth")
    if truth:
        sprite_total = sum(len(v["sprites"]) for v in truth.values())
        font_total = sum(len(v["fonts"]) for v in truth.values())
        tileset_total = sum(len(v["tilesets"]) for v in truth.values())
        check(sprite_total == 2860,
              "A3: truth sprite membership totals 2860 (got %d)" % sprite_total)
        check(font_total == 14,
              "A4: truth font membership totals 14 (got %d)" % font_total)
        check(tileset_total == 13,
              "A5: truth tileset membership totals 13 (got %d)" % tileset_total)
        check(truth["Menus"]["fonts"] and truth["Test"]["fonts"] == ["fnt_times"],
              "A6: font assignment evidence — fnt_times in Test, the 13 others in Menus")
        check(sorted(truth["Dreams"]["tilesets"]) ==
              ["tile_bg_2", "tile_bg_3", "tile_bg_4", "tile_candle"],
              "A7: tileset assignment evidence — Dreams tilesets exact")

    # ==================================================================
    # B-F. integration — full generate into scratch outdir
    # ==================================================================
    import generate
    report = generate.build(outdir=YYP)

    # ---- B. .yyp TextureGroups ----
    yyp_path = os.path.join(YYP, "void_stranger.yyp")
    check(os.path.isfile(yyp_path), "B0: void_stranger.yyp exists in scratch outdir")
    yyp = parse_lenient(yyp_path)
    groups = yyp.get("TextureGroups") or []
    declared = sorted(g["name"] for g in groups)
    want = sorted(AUTHORED_GROUPS + ["Default"])
    check(declared == want,
          "B1: .yyp declares the 11 authored groups + empty Default (got %s)" % declared)
    if groups:
        g0 = groups[0]
        shape_keys = {"$GMTextureGroup", "%Name", "autocrop", "border",
                      "compressFormat", "customOptions", "directory",
                      "groupParent", "isScaled", "loadType", "mipsToGenerate",
                      "name", "resourceType", "resourceVersion", "targets"}
        missing_keys = sorted(shape_keys - set(g0))
        check(not missing_keys and g0.get("resourceType") == "GMTextureGroup"
              and g0.get("resourceVersion") == "2.0",
              "B2: GMTextureGroup entries in the compile-proven modern key shape "
              "(missing: %s)" % missing_keys)

    # ---- C. sprite assignments (all 2860 scaffold sprites) ----
    spr_root = os.path.join(tree_dir := TREE, "sprites")
    proj_spr_root = os.path.join(YYP, "sprites")
    mismatches = []
    missing_yy = []
    missing_meta = []
    sample_checked = 0
    total = 0
    for name in sorted(os.listdir(proj_spr_root)):
        if name.startswith("spr_tile_"):
            continue  # synthesized backing sprites — section D
        yy_path = os.path.join(proj_spr_root, name, name + ".yy")
        meta_path = os.path.join(spr_root, name, "meta.json")
        if not os.path.isfile(yy_path):
            missing_yy.append(name)
            continue
        if not os.path.isfile(meta_path):
            missing_meta.append(name)
            continue
        total += 1
        meta = json.load(open(meta_path, encoding="utf-8"))
        want_group = meta.get("textureGroup")
        yy = parse_lenient(yy_path)
        got = (yy.get("textureGroupId") or {}).get("name")
        if got != want_group:
            mismatches.append((name, want_group, got))
    check(total == 2860, "C0: 2860 scaffold sprites examined (got %d)" % total)
    check(not missing_yy, "C1: no sprite .yy missing (%d)" % len(missing_yy))
    check(not missing_meta, "C2: no tree meta missing (%d)" % len(missing_meta))
    check(not mismatches,
          "C3: every scaffold sprite textureGroupId == tree meta textureGroup "
          "(mismatches: %d, first: %s)" % (len(mismatches), mismatches[:3]))

    # ---- D. tilesets + backing sprites + fonts ----
    ts_mismatches = []
    ts_dir = os.path.join(TREE, "tilesets")
    donor_membership = {}
    for gname, g in truth.items():
        for t in g["tilesets"]:
            donor_membership[t] = gname
    n_ts = 0
    for fn in sorted(os.listdir(ts_dir)):
        if not fn.endswith(".json"):
            continue
        tname = os.path.splitext(fn)[0]
        want_group = donor_membership.get(tname)
        n_ts += 1
        ts_yy = parse_lenient(os.path.join(YYP, "tilesets", tname, tname + ".yy"))
        got_ts = (ts_yy.get("textureGroupId") or {}).get("name")
        backing = parse_lenient(os.path.join(
            YYP, "sprites", "spr_" + tname, "spr_" + tname + ".yy"))
        got_backing = (backing.get("textureGroupId") or {}).get("name")
        if got_ts != want_group or got_backing != want_group:
            ts_mismatches.append((tname, want_group, got_ts, got_backing))
    check(n_ts == 13, "D0: 13 tilesets examined (got %d)" % n_ts)
    check(not ts_mismatches,
          "D1: every tileset + backing sprite textureGroupId == donor group "
          "(mismatches: %d, first: %s)" % (len(ts_mismatches), ts_mismatches[:3]))

    font_mismatches = []
    font_membership = {}
    for gname, g in truth.items():
        for f in g["fonts"]:
            font_membership[f] = gname
    n_fonts = 0
    fonts_tree = os.path.join(TREE, "fonts")
    for fn in sorted(os.listdir(fonts_tree)):
        if not fn.endswith(".json"):
            continue
        fname = os.path.splitext(fn)[0]
        want_group = font_membership.get(fname)
        n_fonts += 1
        fyy = parse_lenient(os.path.join(YYP, "fonts", fname, fname + ".yy"))
        got = (fyy.get("textureGroupId") or {}).get("name")
        if got != want_group:
            font_mismatches.append((fname, want_group, got))
    check(n_fonts == 14, "D2: 14 fonts examined (got %d)" % n_fonts)
    check(not font_mismatches,
          "D3: every font textureGroupId == donor group (mismatches: %d, first: %s)"
          % (len(font_mismatches), font_mismatches[:3]))

    # ---- E. residue sweep ----
    residue = []
    for sub, pattern in (("sprites", 1), ("fonts", 1), ("tilesets", 1)):
        root = os.path.join(YYP, sub)
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if f.endswith(".yy"):
                    p = os.path.join(dirpath, f)
                    if '"texturegroups/Default"' in open(p, encoding="utf-8").read():
                        residue.append(os.path.relpath(p, YYP))
    check(not residue,
          "E1: zero remaining texturegroups/Default references in sprites/fonts/tilesets "
          "(residue: %d, first: %s)" % (len(residue), residue[:3]))

    # ---- F. report + loudness ----
    check(report.get("texgroups_declared") == len(AUTHORED_GROUPS) + 1,
          "F1: report texgroups_declared == 12 (got %r)" % report.get("texgroups_declared"))
    check(report.get("texgroup_sprites_assigned") == 2860,
          "F2: report texgroup_sprites_assigned == 2860 (got %r)"
          % report.get("texgroup_sprites_assigned"))
    check(report.get("texgroup_fonts_assigned") == 14,
          "F3: report texgroup_fonts_assigned == 14 (got %r)" % report.get("texgroup_fonts_assigned"))
    check(report.get("texgroup_tilesets_assigned") == 13,
          "F4: report texgroup_tilesets_assigned == 13 (got %r)" % report.get("texgroup_tilesets_assigned"))
    unmapped_tex = [u for u in report.get("unmapped", []) if u.get("kind") == "texgroup"]
    check(not unmapped_tex,
          "F5: zero texgroup unmapped entries in a healthy generate "
          "(got %d, first: %s)" % (len(unmapped_tex), unmapped_tex[:1]))

    # loudness unit probe: a sprite meta lacking a group MUST produce an
    # unmapped entry — never a silent default.
    fake_dir = tempfile.mkdtemp(prefix="texgroups-loudness-")
    try:
        import copy as _copy
        fake_report = {"unmapped": []}
        os.makedirs(os.path.join(fake_dir, "sprites", "spr_fake"), exist_ok=True)
        with open(os.path.join(fake_dir, "sprites", "spr_fake", "spr_fake.yy"), "w") as f:
            json.dump({"name": "spr_fake",
                       "textureGroupId": {"name": "Default", "path": "texturegroups/Default"}},
                      f)
        with open(os.path.join(fake_dir, "void_stranger.yyp"), "w") as f:
            json.dump({"TextureGroups": [{"name": "Default",
                                          "resourceType": "GMTextureGroup",
                                          "resourceVersion": "2.0"}]}, f)
        fake_meta = {"name": "spr_fake", "textureGroup": None}
        assigned, problems = texgroups.assign_sprite(
            os.path.join(fake_dir, "sprites", "spr_fake", "spr_fake.yy"),
            fake_meta, truth, fake_report)
        check(problems and not assigned,
              "F6: a sprite whose meta lacks a group is LOUD unmapped, never silently "
              "defaulted (assigned=%r problems=%r)" % (assigned, problems))
    finally:
        shutil.rmtree(fake_dir, ignore_errors=True)

    for line in evidence:
        print(line)
    print("test_yypgen_texgroups: %s" % ("PASS" if not failures else "FAIL (%d)" % len(failures)))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
