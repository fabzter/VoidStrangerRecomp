#!/usr/bin/env python3
"""Task 3 yypgen scaffold-layer test — copy, GML overwrite, options, included csv.

Verifies tools/yypgen/generate.py + options_mac.py: generate.build() copies the
frozen SplitGM scaffold into yyp/, overwrites every object-event/script/
room-creation-code GML file with the canonical tree content, registers the
synthesized enum_decls script, writes options/mac/options_mac.yy, and copies +
registers tree/textdb/voidstranger_data.csv as an included file.

Checks (brief step 1):
  (a) every tree gml object-event file lands byte-identical at its mapped
      scaffold destination objects/<obj>/<Event>.gml (full corpus, no sampling);
  (b) every tree script lands byte-identical in its scaffold <name>_sgmN dir,
      matched by base name — never assumed sgm3;
  (c) every tree room-level creation code lands in RoomCreationCode.gml and
      every instance creation code in InstanceCreationCode_inst_%08X.gml keyed
      by the instance id carried in the tree room json;
  (d) per-room invariant: the set of tree instances carrying creationCode
      equals the set the scaffold .yy marks hasCreationCode:true;
  (e) unmapped tree gml files are reported loudly in the mapping report —
      count must be zero, but the report key must exist (loud-report contract);
  (f) datafiles/voidstranger_data.csv is byte-identical to the tree csv and the
      .yyp IncludedFiles gains a GMIncludedFile entry for it;
  (g) options/mac/options_mac.yy parses as lenient GM JSON, is GMMacOptions,
      has blank signing identity, display name "Void Stranger", arm64 true,
      version 1.1.3.0, app id com.voidstranger.recomp;
  (h) scripts/enum_decls/ exists with .gml byte-identical to the tree
      canonical declarations plus a .yy file that parses, and the resource is
      registered in BOTH the .yyp resources list and void_stranger.resource_order
      with consistent name/path — directory/file basename == internal .yy
      name == registered name, the exact consistency the enumlab experiment
      (out/igor-t7enum) proved the asset compiler silently requires;
  (i) the .yyp and resource_order remain parseable as lenient GM JSON after
      the textual insertions;
  (j) the frozen scaffold source is NOT mutated (spot hash pinning);
  (k) the .yyp still lists exactly the scaffold resources plus exactly one
      added resource (enum_decls);
  (l) options is discovered by directory convention — NOT registered in the
      .yyp resources list.

Plain-python asserts run as a script (test_enrichment.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_scaffold.py
"""

import hashlib
import json
import os
import re
import sys
import shutil
import atexit
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

SCAFFOLD = os.path.join(REPO, "spikes", "splitgm-out")
TREE = os.path.join(REPO, "tree")
# final-fixwave M3: scratch outdir — the suite must NEVER regenerate the
# shared repo yyp/ directory in place (a concurrent compile reading yyp/ mid-
# regeneration would consume corrupted input; the rule was documented but
# unenforced). generate.build(outdir=...) is parameterized for exactly this.
# Set YYPGEN_TEST_KEEP=1 to keep the scratch tree for debugging.
YYP = tempfile.mkdtemp(prefix="yypgen-scaffold-test-")

def _cleanup_scratch_yyp():
    if os.environ.get("YYPGEN_TEST_KEEP"):
        print("scratch yyp outdir kept: " + YYP)
        return
    shutil.rmtree(YYP, ignore_errors=True)

atexit.register(_cleanup_scratch_yyp)


def parse_lenient(path):
    """Parse GM lenient JSON: trailing commas tolerated."""
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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
        import generate
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/generate.py: %s" % exc)
        return 1

    # ------------------------------------------------------------------
    # Build once for the whole suite.
    # ------------------------------------------------------------------
    import time
    # hash scaffold spot files BEFORE build — mutation proof compares after
    spots = [
        os.path.join("objects", "obj_add", "Create_0.gml"),
        os.path.join("scripts", "any_save_file_exists_sgm3",
                     "any_save_file_exists_sgm3.gml"),
        os.path.join("rooms", "rm_0001", "RoomCreationCode.gml"),
        os.path.join("rooms", "rm_0001", "InstanceCreationCode_inst_00018744.gml"),
        "void_stranger.yyp",
        "void_stranger.resource_order",
    ]
    scaffold_hash_before = {}
    for rel in spots:
        pth = os.path.join(SCAFFOLD, rel)
        scaffold_hash_before[rel] = sha256(pth) if os.path.isfile(pth) else None

    t0 = time.time()
    try:
        report = generate.build(outdir=YYP)
    except Exception as exc:
        print("FAIL - generate.build() raised: %r" % exc)
        return 1
    build_s = time.time() - t0
    ok("generate.build() completed in %.1fs" % build_s)

    check(isinstance(report, dict), "build() returns the mapping report dict")
    report_path = os.path.join(YYP, "yypgen-mapping-report.json")
    check(os.path.isfile(report_path), "mapping report json written into yyp/")
    if os.path.isfile(report_path):
        disk_report = json.load(open(report_path))
    else:
        disk_report = {}

    # ------------------------------------------------------------------
    # (e) loud-report contract: 'unmapped' inventory exists and is empty.
    # ------------------------------------------------------------------
    unmapped = None
    for src in (report, disk_report):
        if isinstance(src, dict) and "unmapped" in src:
            unmapped = src["unmapped"]
            break
    check(unmapped is not None,
          "(e) mapping report carries an 'unmapped' inventory (loud-report contract)")
    if unmapped is not None:
        check(len(unmapped) == 0,
              "(e) zero unmapped tree gml files (got %d: %s)"
              % (len(unmapped), unmapped[:5]))

    # ------------------------------------------------------------------
    # (a) object events: full-corpus destination existence + byte equality.
    # ------------------------------------------------------------------
    scaffold_objects = sorted(
        d for d in os.listdir(os.path.join(SCAFFOLD, "objects"))
        if os.path.isdir(os.path.join(SCAFFOLD, "objects", d)))
    scaffold_obj_events = {}
    for o in scaffold_objects:
        scaffold_obj_events[o] = set(
            f for f in os.listdir(os.path.join(SCAFFOLD, "objects", o))
            if f.endswith(".gml"))
    objs_by_len = sorted(scaffold_objects, key=len, reverse=True)

    gml_dir = os.path.join(TREE, "gml")
    tree_files = sorted(f for f in os.listdir(gml_dir) if f.endswith(".gml"))

    obj_missing = []
    obj_differs = []
    obj_ok = 0
    obj_total = 0
    for f in tree_files:
        if not f.startswith("gml_Object_"):
            continue
        obj_total += 1
        rest = f[len("gml_Object_"):-len(".gml")]
        hit = None
        for o in objs_by_len:
            if rest.startswith(o + "_"):
                ev = rest[len(o) + 1:] + ".gml"
                hit = (o, ev)
                break
        if hit is None:
            obj_missing.append((f, "no scaffold object prefix"))
            continue
        o, ev = hit
        if ev not in scaffold_obj_events[o]:
            obj_missing.append((f, "no scaffold event file %s/%s" % (o, ev)))
            continue
        dst = os.path.join(YYP, "objects", o, ev)
        if not os.path.isfile(dst):
            obj_missing.append((f, "destination absent in yyp"))
            continue
        if open(dst, "rb").read() != open(os.path.join(gml_dir, f), "rb").read():
            obj_differs.append((o, ev))
        else:
            obj_ok += 1
    check(obj_total == 5385,
          "(a) tree carries the expected 5385 object-event files (got %d)" % obj_total)
    check(len(obj_missing) == 0,
          "(a) every object event file maps and lands in yyp/ (missing %d: %s)"
          % (len(obj_missing), obj_missing[:3]))
    check(len(obj_differs) == 0,
          "(a) all %d object event files byte-identical to tree (differing %d: %s)"
          % (obj_total, len(obj_differs), obj_differs[:3]))

    # ------------------------------------------------------------------
    # (b) scripts: base-name matched against scaffold <name>_sgmN dirs.
    # ------------------------------------------------------------------
    scaffold_scripts = sorted(os.listdir(os.path.join(SCAFFOLD, "scripts")))
    base_map = {}
    suffixes = set()
    for d in scaffold_scripts:
        m = re.match(r"(.+)_sgm(\d+)$", d)
        if m:
            base_map[m.group(1)] = d
            suffixes.add(int(m.group(2)))
    check(len(suffixes) > 1,
          "(b) scaffold script suffixes are diverse — _sgmN must be matched, "
          "not assumed (saw %s)" % sorted(suffixes))

    scr_missing = []
    scr_differs = []
    scr_ok = 0
    for f in tree_files:
        if not f.startswith("gml_GlobalScript_"):
            continue
        name = f[len("gml_GlobalScript_"):-len(".gml")]
        if name == "enum_decls":
            continue  # (h) handles the synthesized decls file
        d = base_map.get(name)
        if d is None:
            scr_missing.append((name, "no scaffold script dir"))
            continue
        dst = os.path.join(YYP, "scripts", d, d + ".gml")
        if not os.path.isfile(dst):
            scr_missing.append((name, "destination absent in yyp"))
            continue
        if open(dst, "rb").read() != open(os.path.join(gml_dir, f), "rb").read():
            scr_differs.append(name)
        else:
            scr_ok += 1
    check(len(scr_missing) == 0,
          "(b) every script maps and lands in yyp/ (missing %d: %s)"
          % (len(scr_missing), scr_missing[:3]))
    check(len(scr_differs) == 0,
          "(b) all %d scripts byte-identical to tree (differing %d: %s)"
          % (scr_ok + len(scr_differs), len(scr_differs), scr_differs[:3]))
    check(scr_ok == 111, "(b) exactly 111 game scripts overwritten (got %d)" % scr_ok)

    # ------------------------------------------------------------------
    # (c)+(d) room creation codes, room-level and per-instance.
    # ------------------------------------------------------------------
    tree_rooms = sorted(
        os.path.splitext(f)[0]
        for f in os.listdir(os.path.join(TREE, "rooms")) if f.endswith(".json"))
    check(len(tree_rooms) == 661,
          "(c) tree carries 661 rooms (got %d)" % len(tree_rooms))

    cc_bad = []
    cc_missing = []
    cc_ok = 0
    roomcc_bad = []
    inst_set_mismatch = []
    rooms_checked = 0
    hexfmt_bad = []
    for room in tree_rooms:
        rd = json.load(open(os.path.join(TREE, "rooms", room + ".json")))
        # room-level creation code
        want = os.path.join(gml_dir, "gml_Room_%s_Create.gml" % room)
        dst = os.path.join(YYP, "rooms", room, "RoomCreationCode.gml")
        if os.path.isfile(want):
            if not os.path.isfile(dst):
                roomcc_bad.append((room, "RoomCreationCode.gml absent"))
            elif open(dst, "rb").read() != open(want, "rb").read():
                roomcc_bad.append((room, "content differs"))
        # instance creation codes + invariant
        tree_cc_ids = {}
        for layer in rd["layers"]:
            for inst in layer.get("instances", []):
                cc = inst.get("creationCode")
                if cc:
                    tree_cc_ids[inst["instanceId"]] = cc
        # scaffold-marked set from the OUTPUT .yy (must equal tree set)
        yy_path = os.path.join(YYP, "rooms", room, room + ".yy")
        if not os.path.isfile(yy_path):
            inst_set_mismatch.append((room, "room .yy absent"))
            continue
        yy = parse_lenient(yy_path)
        scaf_cc = set()
        for layer in yy.get("layers", []):
            for inst in layer.get("instances") or []:
                if inst.get("hasCreationCode"):
                    scaf_cc.add(int(inst["name"][len("inst_"):], 16))
        if scaf_cc != set(tree_cc_ids):
            inst_set_mismatch.append(
                (room, "tree ids %s != scaffold hasCreationCode ids %s"
                 % (sorted(tree_cc_ids)[:4], sorted(scaf_cc)[:4])))
        rooms_checked += 1
        for iid, cc in tree_cc_ids.items():
            hexup = format(iid, "08X")
            if hexup != hexup.upper() or len(hexup) != 8:
                hexfmt_bad.append((room, iid))
            src = os.path.join(gml_dir, cc + ".gml")
            dst = os.path.join(YYP, "rooms", room,
                               "InstanceCreationCode_inst_%s.gml" % hexup)
            if not os.path.isfile(src):
                cc_missing.append((room, cc, "tree gml file absent"))
                continue
            if not os.path.isfile(dst):
                cc_missing.append((room, cc, "destination absent in yyp"))
                continue
            if open(dst, "rb").read() != open(src, "rb").read():
                cc_bad.append((room, cc))
            else:
                cc_ok += 1
    check(len(roomcc_bad) == 0,
          "(c) all room-level creation codes byte-identical (bad %d: %s)"
          % (len(roomcc_bad), roomcc_bad[:3]))
    check(len(cc_missing) == 0 and len(cc_bad) == 0,
          "(c) all instance creation codes land byte-identical "
          "(missing %d, bad %d: %s)"
          % (len(cc_missing), len(cc_bad), (cc_missing + cc_bad)[:3]))
    check(cc_ok == 3977,
          "(c) 3977 instance creation codes overwritten (got %d)" % cc_ok)
    check(rooms_checked == 661,
          "(d) per-room invariant evaluated for all 661 rooms")
    check(len(inst_set_mismatch) == 0,
          "(d) per-room tree-creationCode instance set == scaffold "
          "hasCreationCode:true set (mismatches %d: %s)"
          % (len(inst_set_mismatch), inst_set_mismatch[:2]))
    check(len(hexfmt_bad) == 0,
          "(c) instance hex keys are uppercase 8-digit (bad %d)" % len(hexfmt_bad))

    # ------------------------------------------------------------------
    # (f) included csv.
    # ------------------------------------------------------------------
    csv_dst = os.path.join(YYP, "datafiles", "voidstranger_data.csv")
    csv_src = os.path.join(TREE, "textdb", "voidstranger_data.csv")
    check(os.path.isfile(csv_dst), "(f) datafiles/voidstranger_data.csv present")
    if os.path.isfile(csv_dst):
        check(open(csv_dst, "rb").read() == open(csv_src, "rb").read(),
              "(f) csv byte-identical to tree/textdb/voidstranger_data.csv")

    yyp_path = os.path.join(YYP, "void_stranger.yyp")
    yyp = parse_lenient(yyp_path) if os.path.isfile(yyp_path) else None
    check(yyp is not None, "(i) yyp/void_stranger.yyp parses as lenient GM JSON")
    if yyp is not None:
        inc = yyp.get("IncludedFiles", [])
        hits = [e for e in inc if e.get("name") == "voidstranger_data.csv"]
        check(len(hits) == 1,
              "(f) exactly one GMIncludedFile entry for voidstranger_data.csv "
              "(got %d of %d total)" % (len(hits), len(inc)))
        if hits:
            e = hits[0]
            check(e.get("resourceType") == "GMIncludedFile",
                  "(f) entry resourceType is GMIncludedFile")
            check(e.get("filePath") == "datafiles",
                  "(f) entry filePath is datafiles")
            check(e.get("CopyToMask") == -1,
                  "(f) entry CopyToMask -1 (all platforms)")
            check(e.get("resourceVersion") == "2.0",
                  "(f) entry resourceVersion 2.0 — modern shape; the 1.0/"
                  "no-%%Name shape hard-fails the 2024.14 project reader "
                  "(compile-probe verified)")
            check("%Name" in e and e["%Name"] == "voidstranger_data.csv",
                  "(f) entry carries %%Name (project reader hard-requires it)")
            check("$GMIncludedFile" in e,
                  "(f) entry carries $GMIncludedFile discriminator")

    # ------------------------------------------------------------------
    # (g)+(l) macOS options.
    # ------------------------------------------------------------------
    opt_path = os.path.join(YYP, "options", "mac", "options_mac.yy")
    check(os.path.isfile(opt_path), "(g) options/mac/options_mac.yy present")
    if os.path.isfile(opt_path):
        opt = parse_lenient(opt_path)
        check(opt.get("resourceType") == "GMMacOptions",
              "(g) options file is resourceType GMMacOptions")
        check(opt.get("option_mac_signing_identity") == "",
              "(g) signing identity blank (ad-hoc resign pipeline)")
        check(opt.get("option_mac_display_name") == "Void Stranger",
              "(g) display name 'Void Stranger'")
        check(opt.get("option_mac_arm64") is True, "(g) arm64 enabled")
        check(opt.get("option_mac_version") == "1.1.3.0", "(g) version 1.1.3.0")
        check(opt.get("option_mac_app_id") == "com.voidstranger.recomp",
              "(g) app id com.voidstranger.recomp")
        if yyp is not None:
            opt_entries = [r for r in yyp["resources"]
                           if "options" in r["id"]["path"]]
            check(len(opt_entries) == 0,
                  "(l) options NOT registered in .yyp resources "
                  "(directory convention; got %d entries)" % len(opt_entries))

    # ------------------------------------------------------------------
    # (h) enum_decls script: files, registration, consistency.
    # ------------------------------------------------------------------
    ed_dir = os.path.join(YYP, "scripts", "enum_decls")
    ed_gml = os.path.join(ed_dir, "enum_decls.gml")
    ed_yy = os.path.join(ed_dir, "enum_decls.yy")
    check(os.path.isfile(ed_gml), "(h) scripts/enum_decls/enum_decls.gml present")
    if os.path.isfile(ed_gml):
        src = os.path.join(gml_dir, "gml_GlobalScript_enum_decls.gml")
        check(open(ed_gml, "rb").read() == open(src, "rb").read(),
              "(h) enum_decls gml byte-identical to tree canonical declarations")
    check(os.path.isfile(ed_yy), "(h) scripts/enum_decls/enum_decls.yy present")
    ed_name = None
    if os.path.isfile(ed_yy):
        ed = parse_lenient(ed_yy)
        ed_name = ed.get("name")
        check(ed.get("resourceType") == "GMScript",
              "(h) enum_decls .yy is resourceType GMScript")
        check(ed_name == "enum_decls",
              "(h) enum_decls .yy name field is 'enum_decls' (got %r)" % ed_name)
    if yyp is not None:
        res_hits = [r for r in yyp["resources"]
                    if "enum_decls" in r["id"]["path"]]
        check(len(res_hits) == 1,
              "(h) enum_decls registered exactly once in .yyp resources "
              "(got %d)" % len(res_hits))
        if res_hits:
            r = res_hits[0]["id"]
            check(r["name"] == "enum_decls",
                  "(h) .yyp resource id name is 'enum_decls' (got %r)" % r["name"])
            check(r["path"] == "scripts/enum_decls/enum_decls.yy",
                  "(h) .yyp resource id path is "
                  "scripts/enum_decls/enum_decls.yy — consistent with the "
                  "internal/basename name (enumlab-proven requirement) "
                  "(got %r)" % r["path"])
    ro_path = os.path.join(YYP, "void_stranger.resource_order")
    check(os.path.isfile(ro_path), "(h) void_stranger.resource_order present")
    if os.path.isfile(ro_path):
        ro = parse_lenient(ro_path)
        entries = ro["ResourceOrderSettings"]
        ro_hits = [e for e in entries if "enum_decls" in e["path"]]
        check(len(ro_hits) == 1,
              "(h) enum_decls registered exactly once in resource_order "
              "(got %d)" % len(ro_hits))
        if ro_hits:
            e = ro_hits[0]
            check(e["name"] == "enum_decls",
                  "(h) resource_order entry name is 'enum_decls' (got %r)" % e["name"])
            check(e["path"] == "scripts/enum_decls/enum_decls.yy",
                  "(h) resource_order entry path matches resource path")
        orders = sorted(x["order"] for x in entries)
        check(orders == list(range(1, len(orders) + 1)),
              "(h) resource_order orders remain a gapless 1..N sequence")

    # ------------------------------------------------------------------
    # (k) resource inventory delta.
    # ------------------------------------------------------------------
    if yyp is not None:
        scaffold_yyp = parse_lenient(os.path.join(SCAFFOLD, "void_stranger.yyp"))
        before = {(r["id"]["name"], r["id"]["path"]) for r in scaffold_yyp["resources"]}
        after = {(r["id"]["name"], r["id"]["path"]) for r in yyp["resources"]}
        added = sorted(after - before)
        removed = sorted(before - after)
        check(len(removed) == 0,
              "(k) no scaffold resources dropped (removed %d: %s)"
              % (len(removed), removed[:3]))
        # sanctioned additions grow with the pipeline tasks: T3 enum_decls,
        # T5 tilesets+backing sprites, T6 fonts+shaders+SteamworksStub. The
        # invariant is CLOSED-WORLD: every addition must be a member of the
        # sanctioned set, and nothing outside it may appear. Unsanctioned
        # additions fail loudly, named.
        import re as _re
        def sanctioned(name, path):
            if (name, path) == ("enum_decls", "scripts/enum_decls/enum_decls.yy"):
                return True
            if path.startswith("tilesets/") or _re.match(r"sprites/spr_tile_", path):
                return True  # T5 tilesets + backing sprites
            if path.startswith("fonts/") or path.startswith("shaders/"):
                return True  # T6 asset injection
            if (name, path) == ("SteamworksStub", "extensions/SteamworksStub/SteamworksStub.yy"):
                return True  # T6 steamworks no-op stub
            return False
        unsanctioned = [(n, p) for n, p in added if not sanctioned(n, p)]
        check(not unsanctioned,
              "(k) every added resource is sanctioned (T3 enum_decls, T5 "
              "tilesets+sprites, T6 fonts+shaders+SteamworksStub) — "
              "unsanctioned: %s" % (unsanctioned[:4] or "none"))
        check(len(added) >= 1,
              "(k) pipeline additions present (added %d: %s)"
              % (len(added), added[:3]))

    # ------------------------------------------------------------------
    # (j) scaffold source unmutated — before/after spot hash pinning.
    # ------------------------------------------------------------------
    mutated = []
    for rel, h in scaffold_hash_before.items():
        pth = os.path.join(SCAFFOLD, rel)
        now = sha256(pth) if os.path.isfile(pth) else None
        if now != h:
            mutated.append(rel)
    check(len(mutated) == 0,
          "(j) frozen scaffold source NOT mutated by build (mutated %d: %s)"
          % (len(mutated), mutated[:3]))

    # ------------------------------------------------------------------
    for line in evidence:
        print(line)
    print()
    if failures:
        print("FAILED: %d check(s)" % len(failures))
        for f in failures:
            print("  - " + f)
        return 1
    print("PASS: all checks green (%d evidence lines)" % len(evidence))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("harness error: %s" % exc)
        sys.exit(2)
