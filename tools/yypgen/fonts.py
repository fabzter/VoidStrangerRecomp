#!/usr/bin/env python3
"""yypgen font injection — task 6.

Consumes:
  tree/fonts/<name>.json          extraction font metadata (UndertaleFont)
  tree/fonts/<name>.png           extraction glyph atlas texture
  tree/fonts/glyphs_<name>.csv    extraction glyph metrics (one row per glyph:
                                  char;x;y;w;h;shift;offset — row 0 is the
                                  font summary header)
  tree/fontkerning.json           donor FONT-chunk kerning pairs (T8-kerning —
                                  enriched straight from an ExportAssetSummary
                                  decode of the ORIGINAL data.win by
                                  treebuilder/enrich_font_kerning.py; the
                                  extraction chain provably never carried
                                  kerning). Drives kerningPairs + applyKerning.
  spikes/splitgm-out/__SplitGM_Unrepresented/Fonts/*_<name>.details.txt
                                  extraction details — carries ascenderOffset,
                                  which the tree font jsons DROP (review I1a:
                                  the treebuilder never copied it; vertical
                                  text positioning fidelity lives only here)

Produces:
  <outdir>/fonts/<name>/<name>.yy    GMFont rv2.0 modern shape with the full
                                     extraction glyph table baked in
  <outdir>/fonts/<name>/<name>.png   byte-verbatim extraction atlas
  registrations in void_stranger.yyp resources + resource_order + the
  Fonts GMFolder.

Strategy (brief-mandated, evidence-driven): TEXTURE-FONT INJECTION.

Modern GM fonts are compile-time-generated FROM a TTF — but the .yy format
carries BOTH the TTF identity AND the generated artifacts: the glyph metrics
table and the atlas png sibling. Real projects (Scribble reference, gh api
code search 2026-11-28) commit both. We never had the TTFs — the extraction
IS the only source of truth — so the injection pins the generated artifacts
verbatim:
  regenerateBitmap: false   — the compiler must NOT regenerate (it would need
                              the absent TTF); the committed atlas+glyphs are
                              the font;
  includeTTF: false, TTFName: "", usesSDF: false;
  glyphs: the extraction table verbatim (char/x/y/w/h/shift/offset exact);
  ranges: recomputed as the minimal covering contiguous runs of the glyph
          character set — in the modern format `ranges` is authored-time
          metadata and the glyph table is authoritative, so faithfulness to
          the extraction means covering exactly the glyphs that exist.
  kerningPairs: the donor truth TRANSPOSED in canonical sorted order —
          {amount, first, second} per pair; the compiler maps .yy first/second
          into chunk glyph/entry reversed (compile-probe-proven, see
          build_kerning_pairs), so transposed emission round-trips to the
          donor-exact chunk. applyKerning is 1 exactly when the font carries
          pairs: the FONT chunk has no such flag, so the compile-probe
          comparison of emitted-vs-donor pairs (the comparator's kerning
          dimension) is the behavioral proof. Donor census 2026-11-28:
          fnt_times alone carries 79 pairs / 24 glyphs, all amount -1; the
          other 13 fonts carry none.

Fallback (implemented, inactive unless the compile probe shows stripping):
strategy="fallback" regenerates .yy files with fontName "Arial" +
regenerateBitmap true and lists every affected font in report
["font_fallbacks"] — LOUD, never silent. The compile probe evidence decides:
if the compiled FONT chunk carries the extraction glyph tables, texture-font
injection won; otherwise this module is re-run in fallback mode.

.yy shape evidence: Scribble fonts/fnt_teko/fnt_teko.yy (JujuAdams/Scribble,
compile-proven real project): $GMFont/%Name/rv2.0, the exact key set mirrored
in build_font_yy. The deltarune-chapt5-decomp rv1.0 variant lacks %Name —
rejected: the 2024.14 project reader is %Name-strict (probe-verified in T3's
csv lesson).
"""

import json
import os
import re
import shutil

import regutil

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")

SAMPLE_TEXT = ("abcdef ABCDEF\n0123456789 .,<>\"'&!?\n"
               "the quick brown fox jumps over the lazy dog\n"
               "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG\n"
               "Default character: \u25af (9647)")

FALLBACK_FONT = "Arial"


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


DETAILS_DIR = os.path.join(REPO, "spikes", "splitgm-out",
                           "__SplitGM_Unrepresented", "Fonts")


def details_ascender_offsets():
    """Parse `AscenderOffset: N` out of every *__SplitGM details file,
    keyed by font name. The tree fonts/*.json drop this field entirely —
    these details files are the only extraction artifact carrying it.
    Returns {} when the directory is unavailable (callers go loud)."""
    offsets = {}
    if not os.path.isdir(DETAILS_DIR):
        return offsets
    for f in sorted(os.listdir(DETAILS_DIR)):
        if not f.endswith(".details.txt"):
            continue
        # filename shape: 000000_<name>.details.txt
        stem = f[:-len(".details.txt")]
        name = stem.split("_", 1)[1] if "_" in stem else stem
        txt = open(os.path.join(DETAILS_DIR, f), encoding="utf-8").read()
        m = re.search(r"^AscenderOffset:\s*(-?\d+)", txt, re.M)
        if m:
            offsets[name] = int(m.group(1))
    return offsets


def load_font_kerning(tree_dir):
    """tree/fontkerning.json -> {font: [{first,second,amount}]} — None when absent.

    The donor FONT-chunk kerning lives in this canonical tree artifact
    (T8-kerning; same role as roomcreationorder.json, T7-order). The
    extraction chain provably never carried kerning — ExportFonts emits only
    glyph xywh/shift/offset — so the artifact is enriched straight from an
    ExportAssetSummary.csx decode of the DONOR data.win. Regenerate with:
        ASSETSUMMARY_OUT=... UndertaleModCli load original/data.win -s tools/utmt/ExportAssetSummary.csx
        python3 tools/treebuilder/enrich_font_kerning.py <dump.json>
    """
    path = os.path.join(tree_dir, "fontkerning.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return {name: [dict(p) for p in (v or {}).get("pairs") or []]
            for name, v in doc.get("fonts", {}).items()}


def build_kerning_pairs(pairs):
    """the modern .yy kerningPairs list — {"amount","first","second"} dicts
    in canonical sorted order, key order mirrored from the compile-proven
    reference shape (amount first). The FONT chunk stores kerning per-glyph;
    the .yy flat list is the compile input contract.

    ORIENTATION — probe-proven 2026-11-28 (out/igor-t8kern): the compiler
    maps .yy (first=f, second=s) to chunk pair (glyph=s, entry=f). The chunk
    orientation is semantic: chunk (glyph X, entry Y) means kern when Y
    precedes X — donor pair (44=comma-glyph, 70='F') is the typographically
    correct "F followed by comma tightens". The artifact stores DONOR CHUNK
    truth, so emission transposes: .yy first = pair's second, .yy second =
    pair's first. Verified: identity emission round-trips to exactly the
    transposed chunk (pure transposition, 79/79 pairs, compile probe 1)."""
    out = []
    for p in sorted(pairs, key=lambda q: (q["second"], q["first"])):
        out.append({"amount": int(p["amount"]),
                    "first": int(p["second"]),
                    "second": int(p["first"])})
    return out


def tree_font_names(tree_dir):
    fd = os.path.join(tree_dir, "fonts")
    return sorted(os.path.splitext(f)[0]
                  for f in os.listdir(fd) if f.endswith(".json"))


def glyph_rows(csv_path):
    """extraction glyph csv -> list of dicts, ascending character order."""
    rows = []
    with open(csv_path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = line.split(";")
        rows.append({
            "character": int(parts[0]),
            "x": int(parts[1]),
            "y": int(parts[2]),
            "w": int(parts[3]),
            "h": int(parts[4]),
            "shift": int(parts[5]),
            "offset": int(parts[6]),
        })
    rows.sort(key=lambda r: r["character"])
    return rows


def covering_ranges(rows):
    """minimal contiguous-run ranges covering exactly the glyph characters,
    in the modern .yy {lower, upper} key shape."""
    chars = sorted(set(r["character"] for r in rows))
    if not chars:
        return []
    ranges = []
    start = prev = chars[0]
    for c in chars[1:]:
        if c == prev + 1:
            prev = c
        else:
            ranges.append({"lower": start, "upper": prev})
            start = prev = c
    ranges.append({"lower": start, "upper": prev})
    return ranges


def build_glyphs(rows):
    """the modern .yy glyph table — key order mirrored from the Scribble
    reference (x, y, w, h, character, shift, offset); keyed by character."""
    glyphs = {}
    for r in rows:
        glyphs[str(r["character"])] = {
            "x": r["x"],
            "y": r["y"],
            "w": r["w"],
            "h": r["h"],
            "character": r["character"],
            "shift": r["shift"],
            "offset": r["offset"],
        }
    return glyphs


def build_font_yy(name, meta, rows, strategy="texture", ascender_offset=0,
                  kerning_pairs=None):
    """GMFont .yy in the modern rv2.0 shape.

    strategy "texture":  pin the extraction artifacts (regenerateBitmap false,
                         fontName is faithful metadata, not a compile input).
    strategy "fallback": default-font substitution — regenerateBitmap true,
                         Arial; the glyph table/atlas become dead weight the
                         compiler replaces. Loudly reported by inject()."""
    texture = strategy == "texture"
    kerning_pairs = kerning_pairs or []
    return {
        "$GMFont": "",
        "%Name": name,
        "AntiAlias": int(meta["antiAliasing"]),
        # applyKerning: the .yy contract is 1 exactly when the font carries
        # kerning pairs — GameMaker's font editor documents it as the toggle
        # gating in-game kerning application; the compiled FONT chunk has no
        # such flag, so the compile-probe comparison of the emitted pairs
        # against the donor decode is the proof of correct behavior.
        "applyKerning": 1 if kerning_pairs else 0,
        "ascender": int(meta["ascender"]),
        "ascenderOffset": int(ascender_offset),
        "bold": bool(meta["bold"]),
        "canGenerateBitmap": True,
        "charset": int(meta["charset"]),
        "first": 0,
        "fontName": meta["displayName"] if texture else FALLBACK_FONT,
        "glyphOperations": 0,
        "glyphs": build_glyphs(rows),
        "hinting": 0,
        "includeTTF": False,
        "interpreter": 0,
        "italic": bool(meta["italic"]),
        "kerningPairs": build_kerning_pairs(kerning_pairs),
        "last": 0,
        "lineHeight": 0,
        "maintainGms1Font": False,
        "name": name,
        "parent": {"name": "Fonts", "path": "folders/Fonts.yy"},
        "pointRounding": 0,
        "ranges": covering_ranges(rows),
        "regenerateBitmap": not texture,
        "resourceType": "GMFont",
        "resourceVersion": "2.0",
        "sampleText": SAMPLE_TEXT,
        "sdfSpread": 8,
        "size": float(meta["emSize"]),
        "styleName": "Regular",
        "textureGroupId": {"name": "Default", "path": "texturegroups/Default"},
        "TTFName": "",
        "usesSDF": False,
    }


def asset_order(tree_dir, names):
    pj_path = os.path.join(tree_dir, "project.json")
    try:
        pj = json.load(open(pj_path, encoding="utf-8"))
        order = {e["name"]: e["index"] for e in pj["assetOrders"]["fonts"]}
    except Exception:
        order = {}
    return sorted(names, key=lambda n: (order.get(n, 1 << 30), n))


def inject(project_dir, report, tree_dir=None, strategy="texture"):
    """Inject all tree fonts. Mutates project_dir in place; appends stats +
    loud unmapped entries into report.

    report["font_fallbacks"]: per-font loud report. Empty list = every font
    took the texture-font path. Nonempty = these fonts fell back to the
    default-font substitution — a fidelity regression that must never be
    silent (brief mandate)."""
    tree_dir = tree_dir or TREE
    tf_dir = os.path.join(tree_dir, "fonts")
    names = asset_order(tree_dir, tree_font_names(tree_dir))

    report.setdefault("font_fallbacks", [])
    offsets = details_ascender_offsets()
    kerning = load_font_kerning(tree_dir)
    kern_stats = {"artifact": "present" if kerning is not None else "missing",
                  "fonts_with_kerning": [], "pairs_emitted": 0}
    if kerning is None:
        report["unmapped"].append(
            {"kind": "font-kerning", "file": "fontkerning.json",
             "why": "kerning artifact missing — emitting empty kerningPairs; "
                    "run tools/treebuilder/enrich_font_kerning.py"})
    created = 0
    entries = []
    for name in names:
        meta_path = os.path.join(tf_dir, name + ".json")
        csv_path = os.path.join(tf_dir, "glyphs_%s.csv" % name)
        png_path = os.path.join(tf_dir, name + ".png")
        if not (os.path.isfile(meta_path) and os.path.isfile(csv_path)
                and os.path.isfile(png_path)):
            report["unmapped"].append(
                {"kind": "font", "file": name,
                 "why": "extraction json/csv/png incomplete"})
            continue
        meta = json.load(open(meta_path, encoding="utf-8"))
        rows = glyph_rows(csv_path)
        if name not in offsets:
            report["unmapped"].append(
                {"kind": "font", "file": name,
                 "why": "ascenderOffset details file missing — emitting 0, "
                        "vertical-positioning fidelity unverifiable for this font"})
        if not rows:
            report["unmapped"].append(
                {"kind": "font", "file": name, "why": "glyph csv carries no rows"})
            continue
        use_strategy = strategy
        if strategy == "texture" and not texture_png_usable(png_path, meta):
            # extraction atlas absent/corrupt for this font — the texture path
            # is impossible HERE, fall back per-font (never silently).
            use_strategy = "fallback"
        d = os.path.join(project_dir, "fonts", name)
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d)
        shutil.copyfile(png_path, os.path.join(d, name + ".png"))
        pairs = (kerning or {}).get(name) or []
        _write_json(os.path.join(d, name + ".yy"),
                    build_font_yy(name, meta, rows, strategy=use_strategy,
                                  ascender_offset=offsets.get(name, 0),
                                  kerning_pairs=pairs))
        if pairs:
            kern_stats["fonts_with_kerning"].append(name)
            kern_stats["pairs_emitted"] += len(pairs)
        if use_strategy == "fallback":
            report["font_fallbacks"].append(
                {"font": name,
                 "why": "texture-font injection impossible — extraction atlas "
                        "unusable; substituted %s with regenerateBitmap"
                        % FALLBACK_FONT})
        entries.append((name, "fonts/%s/%s.yy" % (name, name)))
        created += 1
    report["fonts_injected"] = created
    report["font_strategy"] = strategy
    report["font_kerning"] = kern_stats

    yyp_path = os.path.join(project_dir, "void_stranger.yyp")
    ro_path = os.path.join(project_dir, "void_stranger.resource_order")
    regutil.register_folder(yyp_path, ro_path, project_dir, "Fonts", report)
    if entries and regutil.insert_yyp_resources(yyp_path, entries, report) and \
            regutil.append_resource_order(ro_path, entries, report):
        report["fonts_registered"] = len(entries)


def texture_png_usable(png_path, meta):
    """the extraction atlas is usable when it exists and its real dimensions
    match the extraction texture metadata exactly."""
    try:
        with open(png_path, "rb") as f:
            head = f.read(33)
        if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
            return False
        import struct
        w, h = struct.unpack(">II", head[16:24])
        return (w, h) == (meta["texture"]["boundingWidth"],
                          meta["texture"]["boundingHeight"])
    except Exception:
        return False
