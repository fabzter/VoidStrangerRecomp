#!/usr/bin/env python3
"""enrich_font_kerning — merge the original data.win's FONT-chunk kerning
pairs into the tree (task T8-kerning).

Background: the extraction chain provably never carried font kerning —
ExportFonts_hardcoded.csx emits only glyph xywh/shift/offset and the SplitGM
details files carry only scalar properties. Yet the donor FONT chunk carries
real kerning data (census 2026-11-28, out/kern/original-assetsummary.json:
fnt_times alone, 79 pairs across 24 glyphs, every amount -1, every pair
referencing glyphs present in the font's own glyph table). yypgen hardcoded
kerningPairs: [] and the compiled artifact reproduced the loss verbatim —
string_width() of the scrolling menu text diverged in the T8 playback diff
(visual-only). The tree font artifacts are byte-identical passthroughs of
the extraction and must NOT be mutated, so the kerning lives in its own
canonical tree artifact: tree/fontkerning.json (same role and precedent as
tree/roomcreationorder.json, T7-order).

The FONT chunk stores kerning PER GLYPH — glyph X's kerning list carries
entries (Character Y, ShiftModifier) meaning the pair (X, Y) shifts advance
by ShiftModifier. The .yy font resource stores the same data as a flat list
of {amount, first, second} objects — the flat form is the compile input
contract, so the artifact stores it flat in canonical sorted order
(first, then second).

Consumes:
  an ExportAssetSummary.csx dump of the ORIGINAL data.win (kerningPairs
  exported since T8-kerning — regenerating the dump takes ~2 s).
  tree/fonts/*.json + glyphs_*.csv (read-only validation reference)

Produces:
  tree/fontkerning.json — {"version": 1, "source": ..., "fonts":
  {name: {"pairs": [{first,second,amount}], "kerningGlyphs": [...]}}}
  covering EVERY tree font — kerning-free fonts carry an explicit empty
  pair list, so "absent" is never ambiguous with "empty".

Validation (hard errors — the generation pipeline consumes this table
blindly, so corruption must never reach it):
  * every tree font must appear in the dump;
  * no duplicate (first, second) keys inside a font;
  * every pair's first AND second characters must exist in the tree glyph
    table for that font. A dangling reference is REPORTED and the pair is
    DROPPED — never emitted (brief: "report, don't force"). The divergence
    can never be silent: the dropped pairs are pinned into the artifact's
    danglingDropped section, counted in the build report, and the K6
    regression test compares the artifact against the live donor decode
    verbatim, so any dropped pair fails the suite loudly.

Usage:
  ASSETSUMMARY_OUT=... UndertaleModCli load original/data.win -s tools/utmt/ExportAssetSummary.csx
  python3 tools/treebuilder/enrich_font_kerning.py <dump.json> [--tree DIR] [--out PATH]
Exit 0 = written, 1 = validation failure, 2 = harness error.
"""

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")

def tree_font_glyph_chars(tree_dir, name):
    """The glyph-table character set of a tree font, from the extraction csv."""
    path = os.path.join(tree_dir, "fonts", "glyphs_%s.csv" % name)
    chars = set()
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        chars.add(int(line.split(";")[0]))
    return chars


def enrich(dump_path, tree_dir, out_path):
    """Validate the dump against the tree glyph tables and write
    fontkerning.json. Returns stats. Raises ValueError on validation failure."""
    with open(dump_path, encoding="utf-8") as f:
        dump = json.load(f)
    dump_fonts = {f["name"]: f for f in dump.get("fonts", []) if f.get("name")}

    tf_dir = os.path.join(tree_dir, "fonts")
    tree_names = sorted(os.path.splitext(f)[0]
                        for f in os.listdir(tf_dir) if f.endswith(".json"))

    missing = []
    dup_bad = []
    dangling_report = {}
    hard_dangling = 0
    fonts = {}
    total_pairs = 0
    for name in tree_names:
        if name not in dump_fonts:
            missing.append(name)
            continue
        chars = tree_font_glyph_chars(tree_dir, name)
        raw_pairs = dump_fonts[name].get("kerningPairs") or []
        seen = set()
        dups = []
        dangling = []
        clean = []
        for p in raw_pairs:
            try:
                first = int(p["first"])
                second = int(p["second"])
                amount = int(p["amount"])
            except (KeyError, TypeError, ValueError):
                dups.append(("malformed", repr(p)[:60]))
                continue
            key = (first, second)
            if key in seen:
                dups.append(key)
                continue
            seen.add(key)
            if first not in chars or second not in chars:
                dangling.append({"first": first, "second": second, "amount": amount,
                                 "why": "references glyph absent from the glyph table "
                                        "(dropped per brief: report, don't force)"})
                continue
            clean.append({"first": first, "second": second, "amount": amount})
        if dups:
            dup_bad.append((name, dups[:3]))
        if dangling:
            dangling_report[name] = dangling
            hard_dangling += len(dangling)
        clean.sort(key=lambda p: (p["first"], p["second"]))
        fonts[name] = {
            "pairs": clean,
            "kerningGlyphs": sorted(set(p["first"] for p in clean)),
        }
        total_pairs += len(clean)

    problems = []
    if missing:
        problems.append("tree fonts missing from dump: %s" % missing[:5])
    if dup_bad:
        problems.append("duplicate/malformed kerning pairs: %s" % dup_bad[:3])
    if problems:
        raise ValueError("font-kerning enrichment validation failed: %s"
                         % "; ".join(problems))

    doc = {
        "version": 1,
        "source": os.path.basename(dump_path),
        "provenance": "ExportAssetSummary.csx dump of original data.win — "
                      "FONT chunk per-glyph kerning, flattened to canonical "
                      "sorted (first,second) {amount,first,second} pairs",
        "fonts": fonts,
    }
    if dangling_report:
        doc["danglingDropped"] = dangling_report
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")

    return {
        "fonts_enriched": len(fonts),
        "fonts_with_kerning": sorted(n for n in fonts if fonts[n]["pairs"]),
        "total_pairs": total_pairs,
        "dangling_dropped": hard_dangling,
        "out": out_path,
    }


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("dump", help="ExportAssetSummary.csx JSON dump of the original data.win")
    ap.add_argument("--tree", default=TREE)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    tree_dir = args.tree
    out_path = args.out or os.path.join(tree_dir, "fontkerning.json")
    try:
        stats = enrich(args.dump, tree_dir, out_path)
    except ValueError as exc:
        print("FAIL - %s" % exc)
        return 1
    except FileNotFoundError as exc:
        print("HARNESS ERROR - %s" % exc)
        return 2
    print("fontkerning.json written: %s" % stats["out"])
    print("  fonts enriched: %d — with kerning: %s" %
          (stats["fonts_enriched"], stats["fonts_with_kerning"]))
    print("  total pairs: %d — dangling dropped: %d" %
          (stats["total_pairs"], stats["dangling_dropped"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
