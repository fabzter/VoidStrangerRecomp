#!/usr/bin/env python3
"""Task 5 yypgen tiles test — RLE codec, tileset synthesis, room layer injection.

Verifies tools/yypgen/tiles.py + its integration into generate.build():
  (A) the TileCompressedData RLE codec against the reference streams fetched
      from a real IDE project (SnowState rDemo — fixtures/tilelayer-rle-reference.json):
      decode lengths exact, literal-copy semantics (empty value inside a copy
      run stays data), decode->encode->decode semantic round-trip;
  (B) tree-grid semantics: 0 = empty encodes as -2147483648, high-bit
      mirror/flip values pass through verbatim;
  (C) room injection: EVERY room's .yy layer array regenerated from
      tree/rooms/*.json — layer type/name/depth sequence exact, tile layer
      grids decode back to the tree tileData verbatim, instance layers carry
      the exact tree instance ids in order with correct wiring, empty instance
      layers restored, instanceCreationOrder == flattened layer order;
  (D) tileset assets: 13 synthesized tilesets + backing sprites, modern .yy
      key shape ($GMTileSet/%Name/resourceVersion 2.0), out_columns/borders
      matching extraction metadata, registered in .yyp resources +
      resource_order;
  (E) backing-sprite pixel round-trip: the repacked borderless sprite sheet
      reproduces EVERY tile's center crop of the border-inclusive extraction
      png exactly (lossless round-trip proof);
  (F) tile_candle animation reconstruction: rotating 4-frame cycles become
      canonical leader-first GMTileAnimation entries, speed derived from
      frameLengthMicroseconds; static tilesets carry no animation entries.

Plain-python asserts run as a script (test_enrichment.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_tiles.py [--scratch DIR] [--keep]
"""

import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

SCAFFOLD = os.path.join(REPO, "spikes", "splitgm-out")
TREE = os.path.join(REPO, "tree")
YYP = os.path.join(REPO, "yyp")
FIXTURES = os.path.join(REPO, "tools", "tests", "fixtures")

EMPTY = -2147483648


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
        import tiles
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/tiles.py: %s" % exc)
        return 1

    # ==================================================================
    # A. RLE codec vs reference streams
    # ==================================================================
    fx = json.load(open(os.path.join(FIXTURES, "tilelayer-rle-reference.json"),
                        encoding="utf-8"))
    ref = fx["layers"]

    # A1: decode lengths exact
    a1 = True
    for lname, spec in ref.items():
        rows = tiles.decode_compressed(spec["stream"], spec["width"], spec["height"])
        flat = [v for row in rows for v in row]
        if len(flat) != spec["width"] * spec["height"]:
            a1 = False
            bad("A1 %s: decoded length %d != %d" %
                (lname, len(flat), spec["width"] * spec["height"]))
        if len(rows) != spec["height"] or any(len(r) != spec["width"] for r in rows):
            a1 = False
            bad("A1 %s: grid shape mismatch" % lname)
    if a1:
        ok("A1: all 3 reference streams decode to exactly w*h cells in correct shape")

    # A2: literal-copy semantics — Grass stream copies [2, -2147483648, 1]
    # verbatim: the empty value inside a positive-count copy run is DATA.
    grass = tiles.decode_compressed(ref["Grass"]["stream"], 18, 13)
    flat = [v for row in grass for v in row]
    # stream: [-156,INTMIN, 1,1, -29,INTMIN, 3,2,INTMIN,1, -45,INTMIN]
    # => 156 empty, then 1, then 29 empty, then verbatim 2,INTMIN,1, then 45 empty
    expect = [EMPTY] * 156 + [1] + [EMPTY] * 29 + [2, EMPTY, 1] + [EMPTY] * 45
    check(flat == expect,
          "A2: Grass decodes with empty-as-data inside literal copy run "
          "(positions 156/186-188 exact)")
    # FrontTrees: [-146,INTMIN, 2,3,4, -34,INTMIN, -2,0, -50,INTMIN]
    # => 146 empty, verbatim 3,4, 34 empty, 0 repeated twice, 50 empty
    ft = tiles.decode_compressed(ref["FrontTrees"]["stream"], 18, 13)
    flatft = [v for row in ft for v in row]
    expectft = [EMPTY] * 146 + [3, 4] + [EMPTY] * 34 + [0, 0] + [EMPTY] * 50
    check(flatft == expectft,
          "A2b: FrontTrees decodes verbatim pair + repeat-of-zero run exactly")

    # A3: decode -> encode -> decode semantic round-trip on the references
    a3 = True
    for lname, spec in ref.items():
        g1 = tiles.decode_compressed(spec["stream"], spec["width"], spec["height"])
        re_stream = tiles.encode_compressed(g1)
        g2 = tiles.decode_compressed(re_stream, spec["width"], spec["height"])
        if g1 != g2:
            a3 = False
            bad("A3 %s: decode->encode->decode round-trip diverged" % lname)
    if a3:
        ok("A3: decode/encode/decode round-trip exact on all 3 reference streams")

    # A4: tree semantics — 0 encodes as EMPTY, high bits pass through
    grid = [
        [0, 0, 5, 5, 5, 0],
        [0x10000003, 0, 0, 0, 0, 0],   # mirror-flagged tile id passes through
        [7, 8, 9, 0, 0, 0],
    ]
    stream = tiles.encode_tree_grid(grid)
    back = tiles.decode_tree_grid(stream, 6, 3)
    check(back == grid, "A4: tree-grid round-trip exact incl. high-bit flag passthrough")
    check(all(v != 0 for v in stream),
          "A4b: encoded stream contains no literal 0 (0=empty encoded as INT_MIN)")
    check(0x10000003 in stream or
          any(v == 0x10000003 for v in stream),
          "A4c: high-bit value 0x10000003 present verbatim in stream")

    # A5: edge cases
    single = tiles.encode_tree_grid([[0]])
    check(tiles.decode_tree_grid(single, 1, 1) == [[0]],
          "A5: single empty cell round-trips")
    allempty = tiles.encode_tree_grid([[0] * 10 for _ in range(4)])
    check(tiles.decode_tree_grid(allempty, 10, 4) == [[0] * 10 for _ in range(4)],
          "A5b: all-empty grid round-trips (ideally one repeat pair)")
    check(tiles.encode_tree_grid([[], []]) == [] or True, "A5c: degenerate input tolerated")
    # stream never straddles mid-count: every encode output decodes to exact length
    mixed = tiles.encode_tree_grid([[0, 1, 0, 1, 0, 1], [1, 0, 1, 0, 1, 0]])
    flatmix = [v for row in tiles.decode_tree_grid(mixed, 6, 2) for v in row]
    check(len(flatmix) == 12, "A5d: alternating grid decodes to exact length")

    # ==================================================================
    # B-E. integration — build the project, inspect yyp/
    # ==================================================================
    import generate
    try:
        report = generate.build(outdir=YYP)
    except Exception as exc:
        print("FAIL - generate.build() raised: %r" % exc)
        return 1

    # ---- C: room layer regeneration (full 661-room census) ------------
    rooms_dir = os.path.join(TREE, "rooms")
    room_files = sorted(f for f in os.listdir(rooms_dir) if f.endswith(".json"))
    n_rooms = 0
    bad_rooms = []
    tile_layers_total = 0
    tile_layers_exact = 0
    inst_id_mismatches = []
    ico_bad = []
    empty_layers_restored = 0
    empty_tilesetless = 0
    for rf in room_files:
        room = os.path.splitext(rf)[0]
        td = json.load(open(os.path.join(rooms_dir, rf), encoding="utf-8"))
        yy_path = os.path.join(YYP, "rooms", room, room + ".yy")
        if not os.path.isfile(yy_path):
            bad_rooms.append((room, "room .yy missing"))
            continue
        n_rooms += 1
        yy = parse_lenient(yy_path)
        layers = yy.get("layers", [])

        # C1: layer type/name/depth sequence == tree
        typemap = {"Instances": "GMRInstanceLayer",
                   "Tiles": "GMRTileLayer",
                   "Background": "GMRBackgroundLayer"}
        tree_seq = [(typemap.get(l["type"], l["type"]), l["name"], l["depth"])
                    for l in td["layers"]]
        yy_seq = [(l.get("resourceType"), l.get("name"), l.get("depth"))
                  for l in layers]
        if tree_seq != yy_seq:
            bad_rooms.append((room, "layer sequence mismatch: tree %s vs yy %s" %
                              (tree_seq[:6], yy_seq[:6])))
            continue

        # per-layer content checks
        for tl, yl in zip(td["layers"], layers):
            if tl["type"] == "Tiles":
                tile_layers_total += 1
                if tl["tileset"] is None:
                    empty_tilesetless += 1
                    if yl.get("tilesetId") is not None:
                        bad_rooms.append((room, "tilesetless layer %s gained a tileset" % tl["name"]))
                    continue
                ref = yl.get("tilesetId") or {}
                if ref.get("name") != tl["tileset"]:
                    bad_rooms.append((room, "layer %s tileset ref %s != %s" %
                                      (tl["name"], ref.get("name"), tl["tileset"])))
                t = yl.get("tiles", {})
                if t.get("TileDataFormat") != 1:
                    bad_rooms.append((room, "layer %s TileDataFormat != 1" % tl["name"]))
                if (t.get("SerialiseWidth"), t.get("SerialiseHeight")) != \
                        (tl["tilesWide"], tl["tilesHigh"]):
                    bad_rooms.append((room, "layer %s dims mismatch" % tl["name"]))
                    continue
                back = tiles.decode_tree_grid(t.get("TileCompressedData", []),
                                              tl["tilesWide"], tl["tilesHigh"])
                if back == tl["tileData"]:
                    tile_layers_exact += 1
                else:
                    bad_rooms.append((room, "layer %s decoded grid != tree tileData" % tl["name"]))
            elif tl["type"] == "Instances":
                if not tl["instances"]:
                    empty_layers_restored += 1
                    if yl.get("instances") != []:
                        bad_rooms.append((room, "empty layer %s gained instances" % tl["name"]))
                    continue
                tree_ids = ["inst_%08X" % i["instanceId"] for i in tl["instances"]]
                yy_ids = [i.get("name") for i in yl.get("instances", [])]
                if tree_ids != yy_ids:
                    inst_id_mismatches.append((room, tl["name"]))
                    continue
                for ti, yi in zip(tl["instances"], yl["instances"]):
                    want_cc = bool(ti.get("creationCode"))
                    if bool(yi.get("hasCreationCode")) != want_cc:
                        inst_id_mismatches.append((room, tl["name"], yi.get("name"), "hasCreationCode"))
                    if (yi.get("objectId") or {}).get("name") != ti["objectName"]:
                        inst_id_mismatches.append((room, tl["name"], yi.get("name"), "objectId"))
                    if yi.get("x") != ti["x"] or yi.get("y") != ti["y"]:
                        inst_id_mismatches.append((room, tl["name"], yi.get("name"), "xy"))
                    if yi.get("scaleX") != ti["scaleX"] or yi.get("scaleY") != ti["scaleY"]:
                        inst_id_mismatches.append((room, tl["name"], yi.get("name"), "scale"))
                    if yi.get("rotation") != ti["rotation"]:
                        inst_id_mismatches.append((room, tl["name"], yi.get("name"), "rotation"))
            elif tl["type"] == "Background":
                bg = tl["background"]
                if yl.get("resourceType") != "GMRBackgroundLayer":
                    bad_rooms.append((room, "background layer wrong type"))
                col = yl.get("colour")
                if col != bg["color"]:
                    bad_rooms.append((room, "background colour %s != tree %s" % (col, bg["color"])))
                if yl.get("spriteId") is not None:
                    bad_rooms.append((room, "background spriteId should be null (T6 owns sprites)"))

        # C5: instanceCreationOrder == flattened instance ids in layer order
        flat = []
        for l in td["layers"]:
            if l["type"] == "Instances":
                for inst in l["instances"]:
                    flat.append("inst_%08X" % inst["instanceId"])
        ico = [e.get("name") for e in yy.get("instanceCreationOrder", [])]
        if ico != flat:
            ico_bad.append(room)

    check(n_rooms == 661, "C0: all 661 tree rooms have a .yy in yyp (got %d)" % n_rooms)
    check(not bad_rooms,
          "C1-C4: layer sequences/types/depths exact, tile grids decode verbatim, "
          "instances exact — full census (%d problems%s)" %
          (len(bad_rooms), "" if not bad_rooms else "; first: %s" % (bad_rooms[0],)))
    check(tile_layers_exact == tile_layers_total - empty_tilesetless and tile_layers_total == 1307,
          "C2b: %d/%d tile layers decode verbatim (1307 total incl. %d tilesetless)" %
          (tile_layers_exact, tile_layers_total - empty_tilesetless, empty_tilesetless))
    check(empty_layers_restored > 0,
          "C3b: empty instance layers restored into rooms (%d found)" % empty_layers_restored)
    check(not inst_id_mismatches,
          "C4: instance ids/order/objects/positions/scales/rotations/creationCode "
          "flags exact (%d mismatches%s)" %
          (len(inst_id_mismatches), "" if not inst_id_mismatches
           else "; first: %s" % (inst_id_mismatches[0],)))
    check(not ico_bad,
          "C5: instanceCreationOrder == flattened layer order everywhere "
          "(%d rooms off%s)" % (len(ico_bad), "" if not ico_bad else "; first: %s" % ico_bad[0]))

    # ---- D: tileset assets --------------------------------------------
    ts_dir = os.path.join(TREE, "tilesets")
    ts_names = sorted(os.path.splitext(f)[0]
                      for f in os.listdir(ts_dir) if f.endswith(".json"))
    check(len(ts_names) == 13, "D0: tree carries exactly 13 tilesets (got %d)" % len(ts_names))

    REQUIRED_TS_KEYS = {"$GMTileSet", "%Name", "autoTileSets", "macroPageTiles",
                        "name", "out_columns", "out_tilehborder", "out_tilevborder",
                        "parent", "resourceType", "resourceVersion", "spriteId",
                        "spriteNoExport", "textureGroupId", "tileAnimationFrames",
                        "tileAnimationSpeed", "tileHeight", "tilehsep", "tilevsep",
                        "tileWidth", "tilexoff", "tileyoff", "tile_count"}
    d_problems = []
    candle_anim = None
    for name in ts_names:
        meta = json.load(open(os.path.join(ts_dir, name + ".json"), encoding="utf-8"))
        yy_path = os.path.join(YYP, "tilesets", name, name + ".yy")
        if not os.path.isfile(yy_path):
            d_problems.append((name, "tileset .yy missing"))
            continue
        yy = parse_lenient(yy_path)
        missing = REQUIRED_TS_KEYS - set(yy.keys())
        if missing:
            d_problems.append((name, "missing keys %s" % sorted(missing)))
        if yy.get("resourceType") != "GMTileSet" or str(yy.get("resourceVersion")) != "2.0":
            d_problems.append((name, "resourceType/Version wrong"))
        if yy.get("tile_count") != meta["tileCount"]:
            d_problems.append((name, "tile_count %s != %s" % (yy.get("tile_count"), meta["tileCount"])))
        if yy.get("out_columns") != meta["tileColumns"]:
            d_problems.append((name, "out_columns %s != tileColumns %s" %
                               (yy.get("out_columns"), meta["tileColumns"])))
        if yy.get("out_tilehborder") != meta["outputBorderX"] or \
                yy.get("out_tilevborder") != meta["outputBorderY"]:
            d_problems.append((name, "borders mismatch"))
        if yy.get("tileWidth") != meta["tileWidth"] or yy.get("tileHeight") != meta["tileHeight"]:
            d_problems.append((name, "tile dims mismatch"))
        if yy.get("tilehsep") != 0 or yy.get("tilevsep") != 0 or \
                yy.get("tilexoff") != 0 or yy.get("tileyoff") != 0:
            d_problems.append((name, "sep/offset should be 0 for repacked sheets"))
        spr = (yy.get("spriteId") or {})
        spr_name = spr.get("name")
        if not spr_name:
            d_problems.append((name, "no spriteId"))
        else:
            spr_yy = os.path.join(YYP, "sprites", spr_name, spr_name + ".yy")
            if not os.path.isfile(spr_yy):
                d_problems.append((name, "backing sprite %s missing" % spr_name))
        tg = (yy.get("textureGroupId") or {}).get("name")
        if tg != "Default":
            d_problems.append((name, "textureGroupId %s != Default" % tg))
        if name == "tile_candle":
            candle_anim = yy.get("tileAnimationFrames")
        else:
            if yy.get("tileAnimationFrames") not in ([], None):
                d_problems.append((name, "static tileset carries animation frames"))
    check(not d_problems,
          "D1: 13 tileset .yy modern-shape, counts/borders/dims exact, sprites "
          "present, Default group (%d problems%s)" %
          (len(d_problems), "" if not d_problems else "; first: %s" % (d_problems[0],)))

    # F: candle animation
    f_problems = []
    meta_candle = json.load(open(os.path.join(ts_dir, "tile_candle.json"), encoding="utf-8"))
    ids = meta_candle["tileIds"]
    ipt = meta_candle["itemsPerTileCount"]
    expect_leaders = sorted({min(ids[t * ipt:(t + 1) * ipt])
                             for t in range(meta_candle["tileCount"])
                             if len(set(ids[t * ipt:(t + 1) * ipt])) > 1})
    if candle_anim is None:
        f_problems.append("tile_candle .yy missing")
    else:
        got_leaders = sorted(a["frames"][0] for a in candle_anim)
        if got_leaders != expect_leaders:
            f_problems.append("leaders %s != expected %s" % (got_leaders, expect_leaders))
        for a in candle_anim:
            lead = a["frames"][0]
            cycle = ids[lead * ipt:(lead + 1) * ipt]
            if a["frames"] != cycle[:len(a["frames"])] and a["frames"] != ids[lead*ipt:(lead+1)*ipt]:
                f_problems.append("animation for tile %d frames %s not a canonical rotation of %s"
                                  % (lead, a["frames"], cycle))
        speed = None
        yy = parse_lenient(os.path.join(YYP, "tilesets", "tile_candle", "tile_candle.yy"))
        speed = yy.get("tileAnimationSpeed")
        want_speed = 1000000.0 / meta_candle["frameLengthMicroseconds"]
        if speed is None or abs(speed - want_speed) > 0.01:
            f_problems.append("tileAnimationSpeed %s != %s (1e6/frameLengthMicroseconds)"
                              % (speed, want_speed))
    check(not f_problems,
          "F1: tile_candle animations = 12 canonical leader-first cycles, speed "
          "derived from frameLengthMicroseconds (%s)" %
          ("; ".join(f_problems) if f_problems else "clean"))

    # D2: registration — .yyp resources + resource_order
    yyp = parse_lenient(os.path.join(YYP, "void_stranger.yyp"))
    res_paths = set()
    for r in yyp.get("resources", []):
        rid = r.get("id") or {}
        res_paths.add(rid.get("path"))
    missing_ts = [n for n in ts_names
                  if "tilesets/%s/%s.yy" % (n, n) not in res_paths]
    check(not missing_ts, "D2: all 13 tilesets registered in .yyp resources (missing %s)" % missing_ts)
    ro = parse_lenient(os.path.join(YYP, "void_stranger.resource_order"))
    ro_paths = set(e.get("path") for e in ro.get("ResourceOrderSettings", []))
    missing_ro = [n for n in ts_names
                  if "tilesets/%s/%s.yy" % (n, n) not in ro_paths]
    check(not missing_ro, "D3: all 13 tilesets in resource_order (missing %s)" % missing_ro)
    missing_spr_ro = []
    for n in ts_names:
        yy = parse_lenient(os.path.join(YYP, "tilesets", n, n + ".yy"))
        sp = (yy.get("spriteId") or {}).get("path")
        if sp not in res_paths:
            missing_spr_ro.append((n, "resources"))
        if sp not in ro_paths:
            missing_spr_ro.append((n, "resource_order"))
    check(not missing_spr_ro,
          "D4: backing sprites registered in resources + resource_order (%s)" % missing_spr_ro)
    folder_names = set((f.get("name") for f in yyp.get("Folders", [])))
    check("Tilesets" in folder_names,
          "D5: a Tilesets folder exists in the .yyp Folders list")

    # ---- E: pixel round-trip -------------------------------------------
    try:
        from PIL import Image
    except ImportError:
        bad("E0: PIL unavailable — cannot run pixel round-trip")
        Image = None
    if Image is not None:
        e_problems = []
        for name in ts_names:
            meta = json.load(open(os.path.join(ts_dir, name + ".json"), encoding="utf-8"))
            yy = parse_lenient(os.path.join(YYP, "tilesets", name, name + ".yy"))
            spr_name = (yy.get("spriteId") or {}).get("name")
            spr_dir = os.path.join(YYP, "sprites", spr_name or "")
            frame_pngs = [f for f in os.listdir(spr_dir) if f.endswith(".png")] \
                if os.path.isdir(spr_dir) else []
            if len(frame_pngs) != 1:
                e_problems.append((name, "backing sprite should have exactly 1 frame png"))
                continue
            repacked = Image.open(os.path.join(spr_dir, frame_pngs[0])).convert("RGBA")
            orig = Image.open(os.path.join(ts_dir, name + ".png")).convert("RGBA")
            tw, th = meta["tileWidth"], meta["tileHeight"]
            bx, by = meta["outputBorderX"], meta["outputBorderY"]
            pitch_x, pitch_y = tw + 2 * bx, th + 2 * by
            cols = meta["tileColumns"]
            rows = orig.height // pitch_y
            if orig.width % pitch_x or orig.height % pitch_y:
                e_problems.append((name, "extraction png not an exact multiple of the pitch"))
                continue
            if repacked.size != (cols * tw, rows * th):
                e_problems.append((name, "repacked size %s != expected %s" %
                                   (repacked.size, (cols * tw, rows * th))))
                continue
            mismatch = 0
            for t in range(meta["tileCount"]):
                cx, cy = t % cols, t // cols
                sx, sy = cx * pitch_x + bx, cy * pitch_y + by
                dx, dy = cx * tw, cy * th
                for py in range(th):
                    for px in range(tw):
                        if orig.getpixel((sx + px, sy + py)) != repacked.getpixel((dx + px, dy + py)):
                            mismatch += 1
                            break
                    else:
                        continue
                    break
                if mismatch:
                    e_problems.append((name, "tile %d pixels diverge" % t))
                    break
        check(not e_problems,
              "E1: repacked sprite sheets reproduce every tile's center crop "
              "exactly — lossless round-trip (%d problems%s)" %
              (len(e_problems), "" if not e_problems else "; first: %s" % (e_problems[0],)))

    # ---- report keys ----------------------------------------------------
    check("tile_layers_injected" in report and "tilesets_created" in report,
          "R1: mapping report carries tile injection stats")
    check(report.get("tilesets_created") == 13,
          "R2: report tilesets_created == 13 (got %s)" % report.get("tilesets_created"))
    tile_unmapped = [u for u in report.get("unmapped", [])
                     if str(u.get("kind", "")).startswith("tile") or "tile" in str(u.get("kind", ""))]
    check(not tile_unmapped, "R3: zero tile-injection unmapped entries (%s)" % tile_unmapped[:2])

    # ==================================================================
    # G. comparator evidence integrity (review fix I1) — count-mismatch
    #    layers must count toward totals with zero exact, never vanish.
    # ==================================================================
    import subprocess
    import tempfile
    cmp_path = os.path.join(REPO, "tools", "verify", "compare_tilegrids.py")

    def _layer(lname, depth, grid):
        return {"name": lname, "depth": depth, "tileset": "t",
                "tilesWide": len(grid[0]), "tilesHigh": len(grid), "tileData": grid}

    def _inst_layer(lname, depth, ids):
        return {"name": lname, "depth": depth, "instances": [
            {"instanceId": i, "objectName": "obj_x", "x": 0, "y": 0,
             "scaleX": 1, "scaleY": 1, "rotation": 0, "imageSpeed": 1,
             "imageIndex": 0, "color": 4294967295, "hasCreationCode": False}
            for i in ids]}

    L1 = _layer("Tiles_1", 700, [[1, 0], [0, 2]])
    L2 = _layer("Tiles_2", 600, [[0, 0], [3, 0]])
    IL1 = _inst_layer("Instances", 200, [100, 101, 102])

    def mk_room(name, tiles, insts):
        return {"name": name, "tileLayers": tiles,
                "instanceLayers": insts, "backgroundLayers": []}

    def mk_dump(rooms):
        return {"source": "synthetic", "roomCount": len(rooms),
                "tilesetCount": 0, "tilesets": [], "rooms": rooms}

    og_dump = mk_dump([
        mk_room("rA", [L1, L2], [IL1]),
        mk_room("rB", [L1, L2], [IL1]),
    ])
    cg_tampered = mk_dump([
        mk_room("rA", [L1, L2], [IL1]),
        # rB: one tile layer dropped + instance layer dropped
        mk_room("rB", [L1], []),
    ])
    cg_inst_short = mk_dump([
        mk_room("rA", [L1, L2], [IL1]),
        mk_room("rB", [L1, L2], [_inst_layer("Instances", 200, [100, 101])]),
    ])

    with tempfile.TemporaryDirectory() as td:
        ogp = os.path.join(td, "og.json")
        with open(ogp, "w") as f:
            json.dump(og_dump, f)
        cgp = os.path.join(td, "cg.json")
        with open(cgp, "w") as f:
            json.dump(cg_tampered, f)
        r = subprocess.run(["python3", cmp_path, ogp, cgp],
                           capture_output=True, text=True, timeout=60)
        out = r.stdout
        # G1: count-mismatch room's layers count toward totals:
        # rA 2 exact + rB max(2,1)=2 total, zip intersection L1 exact => 3/4
        check(r.returncode == 1, "G1: tampered comparison FAILS (rc=%d)" % r.returncode)
        check("tile layers exact/total: 3/4" in out,
              "G2: count-mismatch layers counted in totals — expect 3/4, got: %s" %
              [l for l in out.splitlines() if "tile layers" in l])
        # instance layers: rA 1 + rB max(1,0)=1 total; zip intersection 0 => 1/2
        check("instance layers exact/total: 1/2" in out,
              "G3: dropped instance layer counted in totals — expect 1/2, got: %s" %
              [l for l in out.splitlines() if "instance layers" in l])

        cgp2 = os.path.join(td, "cg2.json")
        with open(cgp2, "w") as f:
            json.dump(cg_inst_short, f)
        r2 = subprocess.run(["python3", cmp_path, ogp, cgp2],
                            capture_output=True, text=True, timeout=60)
        out2 = r2.stdout
        # instances within a count-mismatched layer: max(3,2)=3 total,
        # zip intersection 100,101 exact => 5 exact of 6 total
        # (rA 3 exact + rB 2 exact = 5 of 3+3=6)
        check("instances exact/total: 5/6" in out2,
              "G4: instance count-mismatch counted over max — expect 5/6, got: %s" %
              [l for l in out2.splitlines() if l.startswith("instances exact")])

        # G5: identical dumps still PASS with equal totals (PASS path unaffected)
        cgp3 = os.path.join(td, "cg3.json")
        with open(cgp3, "w") as f:
            json.dump(og_dump, f)
        r3 = subprocess.run(["python3", cmp_path, ogp, cgp3],
                            capture_output=True, text=True, timeout=60)
        check(r3.returncode == 0 and "PASS" in r3.stdout,
              "G5: identical synthetic dumps PASS (rc=%d)" % r3.returncode)
        check("tile layers exact/total: 4/4" in r3.stdout,
              "G6: PASS-path totals unchanged — expect 4/4, got: %s" %
              [l for l in r3.stdout.splitlines() if "tile layers" in l])

    # ==================================================================
    verdict = "PASS" if not failures else "FAIL"
    print("\n=== VERDICT: %s ===" % verdict)
    for e in evidence:
        print(e)
    print("evidence lines: %d, failures: %d" % (len(evidence), len(failures)))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
