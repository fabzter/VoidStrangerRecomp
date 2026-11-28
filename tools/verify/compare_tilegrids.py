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
    rooms_compared = 0
    layer_total = 0
    layer_exact = 0
    room_mismatches = []
    for name in sorted(og_rooms):
        if name not in cg_rooms:
            continue
        rooms_compared += 1
        a_layers = og_rooms[name]["tileLayers"]
        b_layers = cg_rooms[name]["tileLayers"]
        if len(a_layers) != len(b_layers):
            room_mismatches.append((name, "tile layer count %d vs %d"
                                    % (len(a_layers), len(b_layers))))
            continue
        room_bad = []
        for la, lb in zip(a_layers, b_layers):
            layer_total += 1
            why = []
            if la["name"] != lb["name"]:
                why.append("name %s vs %s" % (la["name"], lb["name"]))
            if la.get("tileset") != lb.get("tileset"):
                why.append("tileset %s vs %s" % (la.get("tileset"), lb.get("tileset")))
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
        if room_bad:
            room_mismatches.append((name, room_bad[:2]))
        else:
            rooms_exact += 1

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

    verdict = "PASS" if (rooms_exact == rooms_compared and not failures
                         and not ts_failures) else "FAIL"

    doc = {
        "verdict": verdict,
        "rooms_exact": rooms_exact,
        "rooms_compared": rooms_compared,
        "rooms_total": len(og_rooms),
        "tile_layers_exact": layer_exact,
        "tile_layers_total": layer_total,
        "missing_rooms": missing,
        "room_mismatches": room_mismatches[:20],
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
    if args.tilesets:
        print("tileset metadata failures: %d" % len(ts_failures))
        for t in ts_failures[:6]:
            print("  TS %s: %s" % (t[0], str(t[1])[:160]))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
