#!/usr/bin/env python3
"""compare_tilegrids.py — THE tile-injection semantic verification.

Compares two ExportTileGrids.csx JSON dumps — one from the original data.win,
one from the 2024.14-compiled game.ios — decoded by the SAME UndertaleModLib
reader, so serialization-generation differences are abstracted away and what
remains is pure semantic content. (Grill resolution 2026-11-28: raw byte
comparison is impossible-by-construction; decoded-array equality is the
strongest achievable correctness claim.)

Per-room per-layer: name sequence, tileset reference, dimensions, and the
decoded uint grid must ALL match. Any tile-grid mismatch = FAIL.

Usage:
  python3 tools/verify/compare_tilegrids.py original.json compiled.json
         [--tilesets] [--json out.json]
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
"""

import argparse
import json
import sys


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def compare_grids(a, b):
    """Returns None if equal, else (row, col, va, vb) of first divergence."""
    if len(a) != len(b):
        return ("shape", len(a), len(b), None)
    for r, (ra, rb) in enumerate(zip(a, b)):
        if len(ra) != len(rb):
            return ("rowlen", r, len(ra), len(rb))
        for c, (va, vb) in enumerate(zip(ra, rb)):
            if va != vb:
                return ("cell", r, c, va, vb)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("original")
    ap.add_argument("compiled")
    ap.add_argument("--tilesets", action="store_true",
                    help="also compare tileset metadata blobs (bonus check)")
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args()

    og = load(args.original)
    cg = load(args.compiled)

    failures = []
    evidence = []

    og_rooms = {r["name"]: r for r in og["rooms"]}
    cg_rooms = {r["name"]: r for r in cg["rooms"]}
    missing = sorted(set(og_rooms) - set(cg_rooms))
    extra = sorted(set(cg_rooms) - set(og_rooms))
    if missing:
        failures.append("rooms missing in compiled: %s" % missing[:5])
    if extra:
        evidence.append("note: extra rooms in compiled (ignored): %s" % extra[:5])

    rooms_exact = 0
    layer_total = 0
    layer_exact = 0
    rooms_compared = 0
    room_mismatches = []
    for name in sorted(og_rooms):
        if name not in cg_rooms:
            continue
        rooms_compared += 1
        a_layers = og_rooms[name]["tileLayers"]
        b_layers = cg_rooms[name]["tileLayers"]
        # totals count every layer present in EITHER dump — count mismatches
        # must not vacuously shrink the evidence base (review fix I1)
        layer_total += max(len(a_layers), len(b_layers))
        count_bad = len(a_layers) != len(b_layers)
        if count_bad:
            room_mismatches.append((name, "tile layer count %d vs %d"
                                    % (len(a_layers), len(b_layers))))
        room_bad = []
        for la, lb in zip(a_layers, b_layers):
            why = []
            if la["name"] != lb["name"]:
                why.append("name %s vs %s" % (la["name"], lb["name"]))
            if la.get("tileset") != lb.get("tileset"):
                why.append("tileset %s vs %s" % (la.get("tileset"), lb.get("tileset")))
            if la.get("depth") != lb.get("depth"):
                why.append("depth %s vs %s" % (la.get("depth"), lb.get("depth")))
            if la["tilesWide"] != lb["tilesWide"] or la["tilesHigh"] != lb["tilesHigh"]:
                why.append("dims %sx%s vs %sx%s" % (la["tilesWide"], la["tilesHigh"],
                                                    lb["tilesWide"], lb["tilesHigh"]))
            else:
                div = compare_grids(la["tileData"], lb["tileData"])
                if div is not None:
                    why.append("grid divergence %s" % (div,))
            if why:
                room_bad.append((la["name"], why))
            else:
                layer_exact += 1
        if room_bad or count_bad:
            if not room_bad and count_bad:
                pass  # mismatch already recorded above
            elif room_bad:
                room_mismatches.append((name, room_bad[:2]))
        else:
            rooms_exact += 1

    # ---- instance + background layers (room regeneration verification) ----
    inst_layer_total = 0
    inst_layer_exact = 0
    inst_total = 0
    inst_exact = 0
    inst_mismatches = []
    bg_layer_total = 0
    bg_layer_exact = 0
    bg_mismatches = []
    have_sections = all("instanceLayers" in r for r in og["rooms"]) and \
        all("instanceLayers" in r for r in cg["rooms"])
    if have_sections:
        for name in sorted(og_rooms):
            if name not in cg_rooms:
                continue
            a_inst = og_rooms[name].get("instanceLayers", [])
            b_inst = cg_rooms[name].get("instanceLayers", [])
            inst_layer_total += max(len(a_inst), len(b_inst))
            if len(a_inst) != len(b_inst):
                inst_mismatches.append((name, "instance layer count %d vs %d"
                                        % (len(a_inst), len(b_inst))))
            for la, lb in zip(a_inst, b_inst):
                why = []
                if la["name"] != lb["name"]:
                    why.append("name %s vs %s" % (la["name"], lb["name"]))
                if la.get("depth") != lb.get("depth"):
                    why.append("depth %s vs %s" % (la.get("depth"), lb.get("depth")))
                ia, ib = la.get("instances", []), lb.get("instances", [])
                if len(ia) != len(ib):
                    why.append("instance count %d vs %d" % (len(ia), len(ib)))
                    inst_total += max(len(ia), len(ib))
                    for xa, xb in zip(ia, ib):
                        iwhy = []
                        for k in ("instanceId", "objectName", "x", "y", "scaleX",
                                  "scaleY", "rotation", "imageSpeed", "imageIndex",
                                  "color", "hasCreationCode"):
                            if xa.get(k) != xb.get(k):
                                iwhy.append("%s %r vs %r" % (k, xa.get(k), xb.get(k)))
                        if iwhy:
                            why.append("inst %s: %s" % (xa.get("instanceId"), iwhy[:2]))
                        else:
                            inst_exact += 1
                else:
                    for xa, xb in zip(ia, ib):
                        inst_total += 1
                        iwhy = []
                        for k in ("instanceId", "objectName", "x", "y", "scaleX",
                                  "scaleY", "rotation", "imageSpeed", "imageIndex",
                                  "color", "hasCreationCode"):
                            if xa.get(k) != xb.get(k):
                                iwhy.append("%s %r vs %r" % (k, xa.get(k), xb.get(k)))
                        if iwhy:
                            why.append("inst %s: %s" % (xa.get("instanceId"), iwhy[:2]))
                        else:
                            inst_exact += 1
                if why:
                    inst_mismatches.append((name, la.get("name"), why[:2]))
                else:
                    inst_layer_exact += 1
            a_bg = og_rooms[name].get("backgroundLayers", [])
            b_bg = cg_rooms[name].get("backgroundLayers", [])
            bg_layer_total += max(len(a_bg), len(b_bg))
            if len(a_bg) != len(b_bg):
                bg_mismatches.append((name, "background layer count %d vs %d"
                                      % (len(a_bg), len(b_bg))))
            for la, lb in zip(a_bg, b_bg):
                why = []
                for k in ("name", "depth", "visible", "foreground", "color",
                          "tiledHorizontally", "tiledVertically", "stretch"):
                    if la.get(k) != lb.get(k):
                        why.append("%s %r vs %r" % (k, la.get(k), lb.get(k)))
                if la.get("sprite") != lb.get("sprite"):
                    why.append("sprite %r vs %r" % (la.get("sprite"), lb.get("sprite")))
                if why:
                    bg_mismatches.append((name, la.get("name"), why[:2]))
                else:
                    bg_layer_exact += 1
    else:
        evidence.append("note: instance/background sections absent in an export — skipped")

    sections_exact = (inst_layer_exact == inst_layer_total and
                      inst_exact == inst_total and
                      bg_layer_exact == bg_layer_total and
                      not inst_mismatches and not bg_mismatches)

    # ---- flat instance creation order (task T7-order) ----
    # The original data.win serializes a per-room flat GameObjects list in
    # AUTHORED creation order — cross-layer and deliberate. The compiler
    # respects the .yy instanceCreationOrder verbatim (probe-proven), so
    # original-vs-compiled flat-order equality is a required invariant.
    # Both ExportInstanceOrder.csx and the T7-order-extended ExportTileGrids.csx
    # carry gameObjectOrder per room; the section is skipped only for legacy or
    # hand-made dumps lacking it in either input (never vacuously PASSes a
    # present-but-divergent one).
    order_total = 0
    order_exact = 0
    order_mismatches = []
    have_order = all("gameObjectOrder" in r for r in og["rooms"]) and \
        all("gameObjectOrder" in r for r in cg["rooms"])
    if have_order:
        for name in sorted(og_rooms):
            if name not in cg_rooms:
                continue
            oa = og_rooms[name].get("gameObjectOrder") or []
            ob = cg_rooms[name].get("gameObjectOrder") or []
            order_total += 1
            if oa != ob:
                order_mismatches.append((name, "order %s vs %s"
                                         % (oa[:8], ob[:8])))
            else:
                order_exact += 1
    else:
        evidence.append("note: gameObjectOrder absent in an export — flat creation-order section skipped")

    ts_failures = []
    if args.tilesets:
        og_ts = {t["name"]: t for t in og["tilesets"]}
        cg_ts = {t["name"]: t for t in cg["tilesets"]}
        for name in sorted(og_ts):
            if name not in cg_ts:
                ts_failures.append((name, "missing in compiled"))
                continue
            a, b = og_ts[name], cg_ts[name]
            for k in ["tileWidth", "tileHeight", "outputBorderX", "outputBorderY",
                      "tileColumns", "tileCount", "itemsPerTileCount",
                      "frameLengthMicroseconds"]:
                if a.get(k) != b.get(k):
                    ts_failures.append((name, "%s %s vs %s" % (k, a.get(k), b.get(k))))
            if a.get("tileIds") != b.get("tileIds"):
                ts_failures.append((name, "tileIds blob differs"))
        extra_ts = sorted(set(cg_ts) - set(og_ts))
        if extra_ts:
            evidence.append("note: extra tilesets in compiled (ignored): %s" % extra_ts[:5])

    order_section_exact = (not have_order) or (order_exact == order_total
                                               and not order_mismatches)
    verdict = "PASS" if (rooms_exact == rooms_compared and not failures
                         and not ts_failures and sections_exact
                         and order_section_exact) else "FAIL"

    doc = {
        "verdict": verdict,
        "rooms_exact": rooms_exact,
        "rooms_compared": rooms_compared,
        "rooms_total": len(og_rooms),
        "tile_layers_exact": layer_exact,
        "tile_layers_total": layer_total,
        "instance_layers_exact": inst_layer_exact,
        "instance_layers_total": inst_layer_total,
        "instances_exact": inst_exact,
        "instances_total": inst_total,
        "background_layers_exact": bg_layer_exact,
        "background_layers_total": bg_layer_total,
        "missing_rooms": missing,
        "room_mismatches": room_mismatches[:20],
        "instance_mismatches": inst_mismatches[:20],
        "background_mismatches": bg_mismatches[:20],
        "creation_orders_exact": order_exact,
        "creation_orders_total": order_total,
        "creation_order_mismatches": order_mismatches[:20],
        "tileset_failures": ts_failures[:20],
        "evidence": evidence,
    }
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2)
            f.write("\n")

    print("=== TILEGRID COMPARE: %s ===" % verdict)
    print("rooms exact/compared/total: %d/%d/%d" % (rooms_exact, rooms_compared, len(og_rooms)))
    print("tile layers exact/total: %d/%d" % (layer_exact, layer_total))
    if missing:
        print("MISSING rooms in compiled: %s" % missing[:5])
    for rm in room_mismatches[:6]:
        print("MISMATCH room %s: %s" % (rm[0], str(rm[1])[:220]))
    print("instance layers exact/total: %d/%d" % (inst_layer_exact, inst_layer_total))
    print("instances exact/total: %d/%d" % (inst_exact, inst_total))
    print("background layers exact/total: %d/%d" % (bg_layer_exact, bg_layer_total))
    if have_order:
        print("creation orders exact/total: %d/%d" % (order_exact, order_total))
        for rm in order_mismatches[:5]:
            print("MISMATCH order room %s: %s" % (rm[0], str(rm[1])[:200]))
    for rm in inst_mismatches[:5]:
        print("MISMATCH inst room %s: %s" % (rm[0], str(rm[1:])[:220]))
    for rm in bg_mismatches[:5]:
        print("MISMATCH bg room %s: %s" % (rm[0], str(rm[1:])[:220]))
    if args.tilesets:
        print("tileset metadata failures: %d" % len(ts_failures))
        for t in ts_failures[:6]:
            print("  TS %s: %s" % (t[0], str(t[1])[:160]))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
