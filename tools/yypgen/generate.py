#!/usr/bin/env python3
"""yypgen scaffold layer — copy frozen SplitGM scaffold, overwrite GML with the
canonical tree, register enum_decls, write macOS options, include the csv.

Consumes:
  spikes/splitgm-out/   frozen scaffold — copied, NEVER mutated
  tree/gml/             canonicalized GML (post enum canonicalization)
  tree/rooms/*.json     room metadata carrying creationCode refs + instance ids
  tree/textdb/voidstranger_data.csv

Produces:
  <outdir>/             complete GameMaker project (default yyp/)
  <outdir>/yypgen-mapping-report.json

Mapping rules (controller-verified 2026-11-28, exact 1:1):
  object events  gml_Object_<obj>_<Event>.gml      -> objects/<obj>/<Event>.gml
  scripts        gml_GlobalScript_<name>.gml       -> scripts/<name>_sgmN/<name>_sgmN.gml
  room CC        gml_Room_<room>_Create.gml        -> rooms/<room>/RoomCreationCode.gml
  instance CC    gml_RoomCC_<room>_<ord>_Create.gml -> rooms/<room>/InstanceCreationCode_inst_%08X.gml
                 (keyed by instanceId uppercase hex from the tree room json)
  enum decls     gml_GlobalScript_enum_decls.gml   -> scripts/enum_decls/ (new resource)
Anything that fails to map lands in the report's `unmapped` list — loudly.

Copy scope: the GameMaker project ONLY (folders/objects/paths/rooms/scripts/
sounds/sprites + the .yyp/.resource_order). SplitGM metadata dirs, reports and
the .splitgmproj are pipeline artifacts, not project content; tasks 5/6 read
them straight from the scaffold.
"""

import json
import os
import re
import shutil

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCAFFOLD = os.path.join(REPO, "spikes", "splitgm-out")
TREE = os.path.join(REPO, "tree")

COPY_ITEMS = [
    "folders",
    "objects",
    "paths",
    "rooms",
    "scripts",
    "sounds",
    "sprites",
    "void_stranger.resource_order",
    "void_stranger.yyp",
]

# enumlab-proven (out/igor-t7enum, runtime 2024.14.2.255): the asset compiler
# SILENTLY DROPS a script asset whose internal .yy name differs from its
# .yy/.gml file basename, and equally drops any script absent from the .yyp
# resources[] registrations — zero errors, zero warnings, and every enum the
# script declared compiles to `push.v builtin.<enumname>` variable reads.
# Directory name, file basename, internal name, registered name must ALL be
# one consistent string. The resource keeps the clean name 'enum_decls'
# (brief: use enum_decls consistently) — no scaffold _sgmN suffix.
ENUM_DECLS_DIR = "enum_decls"
ENUM_DECLS_RESNAME = "enum_decls"
ENUM_DECLS_REL_YY = "scripts/enum_decls/enum_decls.yy"


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def copy_scaffold(scaffold_dir, outdir, report):
    """Copy the project files of the frozen scaffold into outdir (fresh)."""
    if os.path.exists(outdir):
        shutil.rmtree(outdir)
    os.makedirs(outdir)
    missing = []
    for item in COPY_ITEMS:
        src = os.path.join(scaffold_dir, item)
        dst = os.path.join(outdir, item)
        if not os.path.exists(src):
            missing.append(item)
            continue
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    if missing:
        report["unmapped"].append(
            {"kind": "scaffold-missing", "detail": missing,
             "why": "scaffold lacks expected project entries"})


def build_object_event_index(scaffold_dir):
    """object -> (sorted-names-by-length-desc, {obj: set(event filenames)})"""
    objects_dir = os.path.join(scaffold_dir, "objects")
    objects = sorted(d for d in os.listdir(objects_dir)
                     if os.path.isdir(os.path.join(objects_dir, d)))
    events = {}
    for o in objects:
        events[o] = set(
            f for f in os.listdir(os.path.join(objects_dir, o))
            if f.endswith(".gml"))
    return sorted(objects, key=len, reverse=True), events


def overwrite_object_events(tree_gml, outdir, objs_by_len, scaffold_events, report):
    mapped = 0
    for f in sorted(os.listdir(tree_gml)):
        if not f.startswith("gml_Object_") or not f.endswith(".gml"):
            continue
        rest = f[len("gml_Object_"):-len(".gml")]
        hit = None
        for o in objs_by_len:
            if rest.startswith(o + "_"):
                hit = (o, rest[len(o) + 1:] + ".gml")
                break
        if hit is None:
            report["unmapped"].append(
                {"kind": "object-event", "file": f,
                 "why": "no scaffold object is a prefix of the filename"})
            continue
        obj, ev = hit
        if ev not in scaffold_events[obj]:
            report["unmapped"].append(
                {"kind": "object-event", "file": f,
                 "why": "scaffold object %s has no event file %s" % (obj, ev)})
            continue
        dst = os.path.join(outdir, "objects", obj, ev)
        shutil.copyfile(os.path.join(tree_gml, f), dst)
        mapped += 1
    report["object_events_mapped"] = mapped


def overwrite_scripts(tree_gml, scaffold_dir, outdir, report):
    """Match tree scripts to scaffold <name>_sgmN dirs by base name."""
    scaffold_scripts = sorted(os.listdir(os.path.join(scaffold_dir, "scripts")))
    base_map = {}
    for d in scaffold_scripts:
        m = re.match(r"(.+)_sgm(\d+)$", d)
        if not m:
            report["unmapped"].append(
                {"kind": "scaffold-script-dir", "file": d,
                 "why": "scaffold script dir without _sgmN suffix"})
            continue
        base_map[m.group(1)] = d
    mapped = 0
    for f in sorted(os.listdir(tree_gml)):
        if not f.startswith("gml_GlobalScript_") or not f.endswith(".gml"):
            continue
        name = f[len("gml_GlobalScript_"):-len(".gml")]
        if name == ENUM_DECLS_RESNAME:
            continue  # handled by register_enum_decls
        d = base_map.get(name)
        if d is None:
            report["unmapped"].append(
                {"kind": "script", "file": f,
                 "why": "no scaffold script dir matches base name %s" % name})
            continue
        dst = os.path.join(outdir, "scripts", d, d + ".gml")
        shutil.copyfile(os.path.join(tree_gml, f), dst)
        mapped += 1
    report["scripts_mapped"] = mapped
    extra = sorted(b for b in base_map if not os.path.isfile(
        os.path.join(tree_gml, "gml_GlobalScript_%s.gml" % b)))
    if extra:
        report["scaffold_scripts_without_tree"] = extra


def overwrite_room_creation_codes(tree_dir, tree_gml, outdir, report):
    """Room-level and per-instance creation codes.

    The tree room json carries, per instance with a creation code, the
    creationCode ref (gml_RoomCC_<room>_<ord>_Create) and the integer
    instanceId. The scaffold keys the destination file by the instance id as
    uppercase 8-digit hex — the ordinal is only a tree-side artifact.
    """
    rooms_dir = os.path.join(tree_dir, "rooms")
    room_level = 0
    inst_mapped = 0
    rooms = sorted(f for f in os.listdir(rooms_dir) if f.endswith(".json"))
    for rf in rooms:
        room = os.path.splitext(rf)[0]
        rd = json.load(open(os.path.join(rooms_dir, rf), encoding="utf-8"))
        out_room = os.path.join(outdir, "rooms", room)
        if not os.path.isdir(out_room):
            report["unmapped"].append(
                {"kind": "room", "file": rf,
                 "why": "no scaffold room dir %s" % room})
            continue
        # room-level
        cc = rd.get("creationCode")
        if cc:
            src = os.path.join(tree_gml, cc + ".gml")
            dst = os.path.join(out_room, "RoomCreationCode.gml")
            if not os.path.isfile(src):
                report["unmapped"].append(
                    {"kind": "room-creation-code", "file": cc + ".gml",
                     "why": "tree gml file for room-level creation code missing"})
            elif not os.path.isfile(dst):
                report["unmapped"].append(
                    {"kind": "room-creation-code", "file": cc + ".gml",
                     "why": "scaffold RoomCreationCode.gml missing in %s" % room})
            else:
                shutil.copyfile(src, dst)
                room_level += 1
        # per-instance
        for layer in rd["layers"]:
            for inst in layer.get("instances", []):
                ref = inst.get("creationCode")
                if not ref:
                    continue
                iid = inst.get("instanceId")
                if iid is None:
                    report["unmapped"].append(
                        {"kind": "instance-creation-code", "file": ref,
                         "why": "instance in %s carries creationCode but no instanceId" % room})
                    continue
                src = os.path.join(tree_gml, ref + ".gml")
                dst = os.path.join(
                    out_room, "InstanceCreationCode_inst_%08X.gml" % iid)
                if not os.path.isfile(src):
                    report["unmapped"].append(
                        {"kind": "instance-creation-code", "file": ref + ".gml",
                         "why": "tree gml file missing"})
                    continue
                if not os.path.isfile(dst):
                    report["unmapped"].append(
                        {"kind": "instance-creation-code", "file": ref + ".gml",
                         "why": "scaffold file InstanceCreationCode_inst_%08X.gml "
                                "missing in %s" % (iid, room)})
                    continue
                shutil.copyfile(src, dst)
                inst_mapped += 1
    report["room_creation_codes_mapped"] = room_level
    report["instance_creation_codes_mapped"] = inst_mapped


def register_enum_decls(tree_gml, outdir, report):
    """Create scripts/enum_decls/ and register the resource in the .yyp
    resources list and void_stranger.resource_order.

    Textual insertion, not json round-trip: the scaffold files are the format
    template (2-space indent, no trailing commas) and must survive byte-shape.
    """
    src = os.path.join(tree_gml, "gml_GlobalScript_enum_decls.gml")
    d = os.path.join(outdir, "scripts", ENUM_DECLS_DIR)
    os.makedirs(d, exist_ok=True)
    shutil.copyfile(src, os.path.join(d, ENUM_DECLS_DIR + ".gml"))

    # .yy — same key order/style as the scaffold script template. Internal
    # name MUST equal the file basename (enumlab-proven: a mismatch makes the
    # asset compiler silently drop the script, leaving every declared enum
    # unresolved at compile time).
    yy = {
        "$GMScript": "v1",
        "%Name": ENUM_DECLS_RESNAME,
        "isCompatibility": False,
        "isDnD": False,
        "name": ENUM_DECLS_RESNAME,
        "parent": {"name": "Scripts", "path": "folders/Scripts.yy"},
        "resourceType": "GMScript",
        "resourceVersion": "2.0",
    }
    _write_text(os.path.join(d, ENUM_DECLS_DIR + ".yy"),
                json.dumps(yy, indent=2) + "\n")

    # .yyp resources insertion
    yyp_path = os.path.join(outdir, "void_stranger.yyp")
    s = open(yyp_path, encoding="utf-8").read()
    marker = '\n  ],\n  "resourceType": "GMProject"'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "resources-array end marker count %d != 1" % s.count(marker)})
    else:
        entry = (',\n    {\n      "id": {\n        "name": "%s",\n'
                 '        "path": "%s"\n      }\n    }'
                 % (ENUM_DECLS_RESNAME, ENUM_DECLS_REL_YY))
        s = s.replace(marker, entry + marker)
        _write_text(yyp_path, s)

    # resource_order append — order = max+1, compile order is irrelevant for
    # enums ("collapsing enums" pre-pass) and display order is cosmetic.
    ro_path = os.path.join(outdir, "void_stranger.resource_order")
    s = open(ro_path, encoding="utf-8").read()
    tail = "\n  ]\n}"
    if not s.endswith(tail):
        report["unmapped"].append(
            {"kind": "resource-order-structure", "file": "void_stranger.resource_order",
             "why": "file does not end with the expected array close"})
    else:
        ro = parse_lenient(ro_path)
        nxt = max(e["order"] for e in ro["ResourceOrderSettings"]) + 1
        entry = ('    {\n      "name": "%s",\n      "order": %d,\n'
                 '      "path": "%s"\n    }'
                 % (ENUM_DECLS_RESNAME, nxt, ENUM_DECLS_REL_YY))
        s = s[:-len(tail)] + ",\n" + entry + tail
        _write_text(ro_path, s)
    report["enum_decls_registered"] = True


def register_included_csv(tree_dir, outdir, report):
    """Copy tree/textdb/voidstranger_data.csv into datafiles/ and register it
    in the .yyp IncludedFiles.

    Entry shape is the MODERN real-project reference (Scribble / YoYoGames
    GMEXT-Facebook .yyp, IDE 2024-2026 era): $GMIncludedFile + %Name keys,
    resourceVersion 2.0, verbatim including trailing comma. DO NOT use the
    PizzaTower 1.0 shape — the 2024.14 project reader rejects entries without
    %Name: "Cannot load project or resource ... Field \"%Name\": expected"
    (misreported at the AudioGroups line; probe-verified 2026-11-28)."""
    src = os.path.join(tree_dir, "textdb", "voidstranger_data.csv")
    df = os.path.join(outdir, "datafiles")
    os.makedirs(df, exist_ok=True)
    shutil.copyfile(src, os.path.join(df, "voidstranger_data.csv"))

    yyp_path = os.path.join(outdir, "void_stranger.yyp")
    s = open(yyp_path, encoding="utf-8").read()
    marker = '"IncludedFiles": []'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "IncludedFiles empty-array marker count %d != 1" % s.count(marker)})
        return
    entry = ('"IncludedFiles": [\n'
             '    {"$GMIncludedFile":"","%Name":"voidstranger_data.csv",'
             '"CopyToMask":-1,"filePath":"datafiles","name":"voidstranger_data.csv",'
             '"resourceType":"GMIncludedFile","resourceVersion":"2.0",},\n'
             '  ]')
    s = s.replace(marker, entry)
    _write_text(yyp_path, s)
    report["included_files_added"] = ["voidstranger_data.csv"]

# data.win SepMasks enum -> modern .yy collisionKind. The two enums DO NOT
# share numbering: data.win SepMasks AxisAlignedRect=0, while .yy collisionKind
# Precise=0, Rectangle=1 (verified: yy-typings enum CollisionKind repr order,
# gm-forge edit_sprite docs, and the empirical 2026-11-30 triage — a scaffold
# carrying collisionKind=(int)SepMasks compiles every sprite Precise instead
# of Rectangle, changing collision geometry game-wide; first behavioral victim
# rm_0061 dead_end detection against spr_empty-carrying persistent collision
# objects, see out/triage-ide-divergence-report.md). The scaffold is frozen,
# so the correction is applied here at copy time, sourced from the canonical
# tree sprite metadata, never from the scaffold's own (wrong) values.
SEPMASKS_TO_COLLISION_KIND = {
    "AxisAlignedRect": 1,   # Rectangle
    "Precise": 0,
    "PrecisePerFrame": 4,
    "RotatedRect": 5,       # RotatedRectangle — unused in donor
}


def fixup_sprite_collision_kinds(tree_dir, outdir, report):
    """Rewrite collisionKind in every copied sprite .yy from the canonical
    tree metadata. Scaffold sprites all carry collisionKind=0 (Precise) due to
    SplitGM's raw (int)SepMasks emission; donor truth is AxisAlignedRect for
    all 2860 sprites. Synthesized backing sprites (tilesets) do not exist yet
    at this point in the build — tiles.inject owns their collisionKind."""
    sprites_tree = os.path.join(tree_dir, "sprites")
    fixed, missing_meta, missing_yy, already = 0, 0, 0, 0
    sprites_out = os.path.join(outdir, "sprites")
    if not os.path.isdir(sprites_out):
        report["unmapped"].append({
            "kind": "sprite-collisionkind", "file": "sprites/",
            "why": "outdir has no sprites directory (scaffold copy incomplete)"})
        return
    for entry in sorted(os.listdir(sprites_out)):
        yy_path = os.path.join(sprites_out, entry, entry + ".yy")
        if not os.path.isfile(yy_path):
            missing_yy += 1
            continue
        meta_path = os.path.join(sprites_tree, entry, "meta.json")
        if not os.path.isfile(meta_path):
            missing_meta += 1
            continue
        meta = json.load(open(meta_path, encoding="utf-8"))
        sep = (meta.get("props") or {}).get("separateMasks")
        kind = SEPMASKS_TO_COLLISION_KIND.get(sep)
        if kind is None:
            report["unmapped"].append({
                "kind": "sprite-collisionkind", "file": entry,
                "why": "unknown separateMasks value %r in tree metadata" % (sep,)})
            continue
        yy = parse_lenient(yy_path)
        if yy.get("collisionKind") == kind:
            already += 1
            continue
        yy["collisionKind"] = kind
        with open(yy_path, "w", encoding="utf-8") as f:
            json.dump(yy, f, indent=2)
            f.write("\n")
        fixed += 1
    report["sprite_collisionkinds_fixed"] = fixed
    report["sprite_collisionkinds_already_correct"] = already
    if missing_meta:
        report["sprite_collisionkinds_missing_tree_meta"] = missing_meta
    if missing_yy:
        report["sprite_collisionkinds_missing_yy"] = missing_yy


def backgrounds_evidence(tree_dir, report):
    """Task 6 backgrounds finding — confirmation, not injection.

    tree/backgrounds/*.json is a DUPLICATE VIEW of the tileset class: every
    entry is isTileset=true and the name set is identical to tree/tilesets
    (GMAssetCompiler compiles tilesets into the BGND chunk — the compiled
    'backgrounds' ARE the tilesets; bk=13 resolved to exactly the 13
    tilesets). Room background layers are all spriteless color layers, fully
    regenerated by tiles.inject (T5) and verified byte-exact against the
    original compiled rooms. Tree GML references no layer_background_* API
    and no background asset names outside the tileset namespace. Therefore
    the background asset class contributes ZERO additional resources — this
    function pins the finding as build-report evidence instead of injecting
    anything."""
    bg_dir = os.path.join(tree_dir, "backgrounds")
    ts_dir = os.path.join(tree_dir, "tilesets")
    non_tileset = []
    bg_names = []
    if os.path.isdir(bg_dir):
        for f in sorted(os.listdir(bg_dir)):
            if not f.endswith(".json"):
                continue
            meta = json.load(open(os.path.join(bg_dir, f), encoding="utf-8"))
            bg_names.append(os.path.splitext(f)[0])
            if not meta.get("isTileset"):
                non_tileset.append(f)
    ts_names = sorted(os.path.splitext(f)[0]
                      for f in os.listdir(ts_dir) if f.endswith(".json"))
    finding = {
        "backgrounds_total": len(bg_names),
        "non_tileset_backgrounds": non_tileset,
        "names_match_tilesets": sorted(bg_names) == ts_names,
    }
    if non_tileset:
        report["unmapped"].append(
            {"kind": "backgrounds", "file": non_tileset[0],
             "why": "non-tileset background assets exist — T6 background "
                    "injection assumption broken, needs review"})
    report["backgrounds_finding"] = finding
    report["backgrounds_injected"] = 0


def build(outdir=None, scaffold_dir=None, tree_dir=None, platforms=("mac",), donor_dir=None):
    """Build the complete .yyp project. Returns the mapping report dict."""
    scaffold_dir = scaffold_dir or SCAFFOLD
    tree_dir = tree_dir or TREE
    outdir = outdir or os.path.join(REPO, "yyp")
    tree_gml = os.path.join(tree_dir, "gml")

    report = {
        "scaffold": scaffold_dir,
        "tree": tree_dir,
        "outdir": outdir,
        "unmapped": [],
    }

    copy_scaffold(scaffold_dir, outdir, report)

    # Sprite collision masks: correct the scaffold's inverted collisionKind
    # before anything downstream consumes the project (compile reads .yy only).
    fixup_sprite_collision_kinds(tree_dir, outdir, report)

    objs_by_len, scaffold_events = build_object_event_index(scaffold_dir)
    overwrite_object_events(tree_gml, outdir, objs_by_len, scaffold_events, report)
    overwrite_scripts(tree_gml, scaffold_dir, outdir, report)
    overwrite_room_creation_codes(tree_dir, tree_gml, outdir, report)
    register_enum_decls(tree_gml, outdir, report)
    register_included_csv(tree_dir, outdir, report)

    backgrounds_evidence(tree_dir, report)

    import fonts
    fonts.inject(outdir, report, tree_dir=tree_dir)

    import shaders
    shaders.inject(outdir, report, tree_dir=tree_dir)

    import steamstub
    steamstub.inject(outdir, report, tree_dir=tree_dir)

    import tiles
    tiles.inject(outdir, report, tree_dir=tree_dir)

    # phase 3: sound conversion attributes from donor truth (compression bit,
    # channel format, sample rate) — without this the compiler decodes music
    # to PCM (~1.1GB regression) and downmixes stereo sfx to mono. Must run
    # before the platform layer, order-independent of the other injectors.
    import sounds
    sounds.inject(outdir, report, tree_dir=tree_dir)

    # F1: texture groups last — the sweep covers every resource the earlier
    # injectors create (scaffold sprites, synthesized backing sprites +
    # tilesets, fonts), so it must run after all of them.
    import texgroups
    texgroups.inject(outdir, report, tree_dir=tree_dir)

    # Platform layer: options + referenced assets. platforms=None/empty skips
    # emission entirely (compile-less validation loops); "all" emits every
    # supported target — they coexist in one project by directory convention.
    if platforms:
        if "all" in platforms:
            platforms = ("mac", "windows", "linux")
        import platforms as platform_registry
        written = platform_registry.emit_options(outdir, platforms)
        report["platforms"] = list(platforms)
        report["options_written"] = [os.path.relpath(p, outdir) for p in written]

        from platforms import assets
        donor = donor_dir or os.path.join(REPO, "original")
        report["option_assets"] = assets.synthesize(
            outdir, donor, platforms, log=lambda m: print(m))

    report_path = os.path.join(outdir, "yypgen-mapping-report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    return report


if __name__ == "__main__":
    import sys
    argv = sys.argv[1:]
    plats = None
    if "--platform" in argv:
        i = argv.index("--platform")
        plats = tuple(argv[i + 1].split(","))
        argv = argv[:i] + argv[i + 2:]
    out = argv[0] if argv else None
    kw = {"platforms": plats} if plats else {}
    r = build(outdir=out, **kw)
    print("object events mapped: %d" % r.get("object_events_mapped", 0))
    print("scripts mapped: %d" % r.get("scripts_mapped", 0))
    print("room creation codes mapped: %d" % r.get("room_creation_codes_mapped", 0))
    print("instance creation codes mapped: %d" % r.get("instance_creation_codes_mapped", 0))
    print("unmapped: %d" % len(r["unmapped"]))
    for u in r["unmapped"][:20]:
        print("  UNMAPPED %s %s — %s" % (u.get("kind"), u.get("file"), u.get("why")))
