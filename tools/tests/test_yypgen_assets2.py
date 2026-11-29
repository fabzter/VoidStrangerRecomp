#!/usr/bin/env python3
"""Task 6 yypgen assets2 test — fonts, shaders, steamworks stub, backgrounds.

Verifies tools/yypgen/fonts.py + shaders.py + steamstub.py and their
integration into generate.build():

  (S) steamworks stub census completeness: EVERY `steam_`-prefixed bare token
      in tree GML (regex \\bsteam_\\w+ — scr_steam_* script assets are word-
      interior and excluded by construction) is both declared in the
      SteamworksStub GMExtension .yy AND defined as a function in the
      extension's GML file; every function is a deterministic no-op returning
      failure semantics (`return false` / bare `return`); argument counts
      match the original Steamworks_x64.dll extension metadata in
      tree/extensions/steamworks.json; the census result is consistent with
      the controller-pinned .superpowers census fixture (same symbol set);
  (H) shader .yy pairs: 7 shaders in shaders/<name>/, modern GMShader rv2.0
      shape ($GMShader/%Name/resourceVersion 2.0/type 1), and the <name>.fsh +
      <name>.vsh sources byte-identical to the USER-AUTHORED content of
      tree/shaders/<name>/{fsh,vsh}.glsl — everything after the first
      `#define _YY_GLSLES_ 1` line. The extraction carries the engine template
      inline (runtime shape); the compiler prepends it itself, so the IDE
      input is the template-stripped user content (compile-probe-cracked);
  (F) font injection: 14 fonts in fonts/<name>/, modern GMFont shape,
      glyph table entry count == extraction glyph csv row count with per-glyph
      character/x/y/w/h/shift/offset exact, texture png byte-identical,
      png dimensions match extraction texture metadata, ranges cover the
      glyph character set, size/bold/italic/charset/antiAliasing match
      extraction, regenerateBitmap disabled (texture-font strategy), and the
      loud-report fallback list is EMPTY (a nonempty list means some font
      fell back to substitution — surfaced, never silent);
  (K) font kerning pairs (task T8-kerning): tree/fontkerning.json carries the
      donor FONT-chunk kerning (79 pairs on fnt_times, 24 glyphs, all amount
      -1, zero pairs on the other 13 fonts); every kerning-bearing font .yy
      emits kerningPairs TRANSPOSED (compile-probe-proven: the compiler maps
      .yy first/second to chunk entry/glyph reversed, so transposed emission
      round-trips to the donor-exact chunk) in canonical sorted order with
      applyKerning 1, every kerning-free font emits kerningPairs [] with
      applyKerning 0; the comparator full-field function detects kerning
      tampers (added/missing/revalued pair); enrich_font_kerning validates
      dumps fail-closed (duplicate keys, missing fonts, malformed entries all
      refuse to write) while dangling glyph references are dropped+reported
      per the brief's report-don't-force mandate;
  (B) backgrounds finding: tree/backgrounds/*.json are ALL tilesets
      (isTileset true) byte-identical names with tree/tilesets — the
      background asset class has zero non-tileset members, every room
      background layer is spriteless, and tree GML references no
      layer_background*/background-index API — nothing to inject, the test
      pins this as the documented zero-work outcome;
  (R) registration: every font/shader/extension in .yyp resources +
      resource_order with resolvable paths; Fonts/Shaders/Extensions GMFolder
      entries present; build report stats; zero unmapped entries.

Plain-python asserts run as a script (test_yypgen_tiles.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_assets2.py
"""

import json
import os
import re
import sys
import tempfile
import shutil
import atexit

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

TREE = os.path.join(REPO, "tree")
# final-fixwave M3: scratch outdir — the suite must NEVER regenerate the
# shared repo yyp/ directory in place (a concurrent compile reading yyp/ mid-
# regeneration would consume corrupted input; the rule was documented but
# unenforced). generate.build(outdir=...) is parameterized for exactly this.
# Set YYPGEN_TEST_KEEP=1 to keep the scratch tree for debugging.
YYP = tempfile.mkdtemp(prefix="yypgen-assets2-test-")

def _cleanup_scratch_yyp():
    if os.environ.get("YYPGEN_TEST_KEEP"):
        print("scratch yyp outdir kept: " + YYP)
        return
    shutil.rmtree(YYP, ignore_errors=True)

atexit.register(_cleanup_scratch_yyp)
SDD = os.path.join(REPO, ".superpowers", "sdd", "2026-11-28-phase3-yyp-completion")


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def parse_lenient_text(s):
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def tree_font_names():
    return sorted(os.path.splitext(f)[0]
                  for f in os.listdir(os.path.join(TREE, "fonts"))
                  if f.endswith(".json"))


def tree_shader_names():
    sd = os.path.join(TREE, "shaders")
    return sorted(d for d in os.listdir(sd)
                  if os.path.isdir(os.path.join(sd, d)))


def glyph_rows(name):
    """extraction glyph csv -> list of dicts (row 0 is the font summary header)."""
    rows = []
    path = os.path.join(TREE, "fonts", "glyphs_%s.csv" % name)
    with open(path, encoding="utf-8") as f:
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
    return rows


def steam_census_tokens():
    """grep the tree GML for bare steam_-prefixed tokens — the ground truth."""
    tokens = set()
    gml_dir = os.path.join(TREE, "gml")
    for fn in os.listdir(gml_dir):
        if not fn.endswith(".gml"):
            continue
        src = open(os.path.join(gml_dir, fn), encoding="utf-8").read()
        tokens.update(re.findall(r"\bsteam_\w+", src))
    return tokens


def png_dimensions(path):
    with open(path, "rb") as f:
        head = f.read(33)
    import struct
    return struct.unpack(">II", head[16:24])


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

    missing = []
    for mod in ("fonts", "shaders", "steamstub"):
        try:
            __import__(mod)
        except ImportError as exc:
            missing.append("%s (%s)" % (mod, exc))
    if missing:
        print("FAIL - cannot import tools/yypgen modules: %s" % ", ".join(missing))
        return 1

    import generate
    try:
        report = generate.build(outdir=YYP)
    except Exception as exc:
        print("FAIL - generate.build() raised: %r" % exc)
        return 1

    # ==================================================================
    # B. backgrounds finding — the documented zero-work outcome
    # ==================================================================
    bg_dir = os.path.join(TREE, "backgrounds")
    bg_jsons = sorted(f for f in os.listdir(bg_dir) if f.endswith(".json"))
    non_tileset = []
    for f in bg_jsons:
        meta = json.load(open(os.path.join(bg_dir, f), encoding="utf-8"))
        if not meta.get("isTileset"):
            non_tileset.append(f)
    check(not non_tileset,
          "B1: every tree/backgrounds entry is a tileset (isTileset true) — "
          "zero non-tileset background assets to inject (%d files)" % len(bg_jsons))
    ts_names = sorted(os.path.splitext(f)[0]
                      for f in os.listdir(os.path.join(TREE, "tilesets"))
                      if f.endswith(".json"))
    check(sorted(os.path.splitext(f)[0] for f in bg_jsons) == ts_names,
          "B2: tree/backgrounds names == tree/tilesets names verbatim "
          "(duplicate view of the tileset class, not a separate asset class)")
    # no layer_background / legacy background API use in tree GML
    gml_dir = os.path.join(TREE, "gml")
    lb_hits = []
    for fn in os.listdir(gml_dir):
        if not fn.endswith(".gml"):
            continue
        src = open(os.path.join(gml_dir, fn), encoding="utf-8").read()
        for m in re.finditer(r"\blayer_background_\w+", src):
            lb_hits.append((fn, m.group(0)))
    check(not lb_hits,
          "B3: tree GML references no layer_background_* API "
          "(background layers are purely declarative, owned by T5)")

    # ==================================================================
    # H. shaders — verbatim GLSL pairs, modern .yy shape, registration
    # ==================================================================
    shader_names = tree_shader_names()
    check(len(shader_names) == 7,
          "H0: tree carries exactly 7 shaders (got %d)" % len(shader_names))
    h_problems = []
    for name in shader_names:
        d = os.path.join(YYP, "shaders", name)
        yy_path = os.path.join(d, name + ".yy")
        fsh_path = os.path.join(d, name + ".fsh")
        vsh_path = os.path.join(d, name + ".vsh")
        for p, label in ((yy_path, ".yy"), (fsh_path, ".fsh"), (vsh_path, ".vsh")):
            if not os.path.isfile(p):
                h_problems.append((name, "missing %s" % label))
        if not os.path.isfile(yy_path):
            continue
        yy = parse_lenient(yy_path)
        if yy.get("resourceType") != "GMShader":
            h_problems.append((name, "resourceType != GMShader"))
        if str(yy.get("resourceVersion")) != "2.0":
            h_problems.append((name, "resourceVersion != 2.0"))
        if "$GMShader" not in yy or "%Name" not in yy:
            h_problems.append((name, "missing $GMShader/%Name modern keys"))
        if yy.get("type") != 1:
            h_problems.append((name, "type != 1 (GLSL ES)"))
        if (yy.get("parent") or {}).get("path") != "folders/Shaders.yy":
            h_problems.append((name, "parent not folders/Shaders.yy"))
        # user-authored content byte-identity: the injected source must equal
        # the tree content after the first `#define _YY_GLSLES_ 1` line
        # (template strip — see shaders.py module docstring)
        import shaders as _shaders_mod
        for kind, out_name in (("fsh", name + ".fsh"), ("vsh", name + ".vsh")):
            raw = open(os.path.join(TREE, "shaders", name, kind + ".glsl"),
                       encoding="utf-8").read()
            want, stripped = _shaders_mod.strip_engine_template(raw)
            if stripped == 0:
                h_problems.append((name, "tree %s.glsl lacks the template marker" % kind))
                continue
            out_path = os.path.join(d, out_name)
            if os.path.isfile(out_path) and open(out_path, encoding="utf-8").read() != want:
                h_problems.append((name, ".%s not byte-identical to template-stripped user content" % kind))
    check(not h_problems,
          "H1-H4: 7 shaders — modern .yy shape, type 1, .fsh/.vsh byte-identical "
          "to template-stripped user content (%d problems%s)" %
          (len(h_problems), "" if not h_problems else "; first: %s" % (h_problems[0],)))

    # ==================================================================
    # F. fonts — texture-font injection fidelity
    # ==================================================================
    font_names = tree_font_names()
    check(len(font_names) == 14,
          "F0: tree carries exactly 14 fonts (got %d)" % len(font_names))
    f_problems = []
    for name in font_names:
        meta = json.load(open(os.path.join(TREE, "fonts", name + ".json"), encoding="utf-8"))
        d = os.path.join(YYP, "fonts", name)
        yy_path = os.path.join(d, name + ".yy")
        png_path = os.path.join(d, name + ".png")
        if not os.path.isfile(yy_path):
            f_problems.append((name, "font .yy missing"))
            continue
        if not os.path.isfile(png_path):
            f_problems.append((name, "font texture png missing"))
            continue
        yy = parse_lenient(yy_path)
        if yy.get("resourceType") != "GMFont":
            f_problems.append((name, "resourceType != GMFont"))
        if str(yy.get("resourceVersion")) != "2.0":
            f_problems.append((name, "resourceVersion != 2.0"))
        for key in ("$GMFont", "%Name"):
            if key not in yy:
                f_problems.append((name, "missing modern key %s" % key))
        if (yy.get("parent") or {}).get("path") != "folders/Fonts.yy":
            f_problems.append((name, "parent not folders/Fonts.yy"))
        # texture-font strategy markers
        if yy.get("regenerateBitmap") is not False:
            f_problems.append((name, "regenerateBitmap != false — not the texture-font strategy"))
        if yy.get("includeTTF") is not False:
            f_problems.append((name, "includeTTF != false"))
        if yy.get("usesSDF") is not False:
            f_problems.append((name, "usesSDF != false"))
        # extraction metadata fidelity
        if float(yy.get("size") or 0) != float(meta["emSize"]):
            f_problems.append((name, "size %s != emSize %s" % (yy.get("size"), meta["emSize"])))
        if bool(yy.get("bold")) != bool(meta["bold"]):
            f_problems.append((name, "bold mismatch"))
        if bool(yy.get("italic")) != bool(meta["italic"]):
            f_problems.append((name, "italic mismatch"))
        if int(yy.get("charset") or 0) != int(meta["charset"]):
            f_problems.append((name, "charset mismatch"))
        if int(yy.get("AntiAlias") or 0) != int(meta["antiAliasing"]):
            f_problems.append((name, "AntiAlias %s != extraction %s" %
                               (yy.get("AntiAlias"), meta["antiAliasing"])))
        # glyph table exact
        glyphs = yy.get("glyphs") or {}
        rows = glyph_rows(name)
        if len(glyphs) != len(rows):
            f_problems.append((name, "glyph count %d != csv rows %d" % (len(glyphs), len(rows))))
        else:
            sample_bad = []
            for row in rows:
                g = glyphs.get(str(row["character"]))
                if not g:
                    sample_bad.append(("missing", row["character"]))
                    continue
                for k in ("x", "y", "w", "h", "shift", "offset", "character"):
                    if int(g.get(k, -99999)) != int(row[k]):
                        sample_bad.append((row["character"], k, g.get(k), row[k]))
                        break
            if sample_bad:
                f_problems.append((name, "glyph values diverge: first %s" % (sample_bad[0],)))
        # ranges cover the character set
        chars = sorted(int(r["character"]) for r in rows)
        covered = set()
        for rng in yy.get("ranges") or []:
            lo = rng.get("lower")
            hi = rng.get("upper")
            if lo is None or hi is None:
                f_problems.append((name, "range missing lower/upper keys: %s" % rng))
                break
            for c in range(int(lo), int(hi) + 1):
                covered.add(c)
        missing_chars = [c for c in chars if c not in covered]
        if missing_chars:
            f_problems.append((name, "ranges do not cover glyphs: first missing %d" %
                               missing_chars[0]))
        # texture png byte-identical + dims match extraction metadata
        tree_png = open(os.path.join(TREE, "fonts", name + ".png"), "rb").read()
        out_png = open(png_path, "rb").read()
        if tree_png != out_png:
            f_problems.append((name, "texture png not byte-identical"))
        w, h = png_dimensions(png_path)
        if (w, h) != (meta["texture"]["boundingWidth"], meta["texture"]["boundingHeight"]):
            f_problems.append((name, "png dims %dx%d != extraction texture %dx%d" %
                               (w, h, meta["texture"]["boundingWidth"],
                                meta["texture"]["boundingHeight"])))
    check(not f_problems,
          "F1-F7: 14 fonts texture-injected — glyph tables exact, textures "
          "byte-identical, ranges cover glyph sets, metadata faithful "
          "(%d problems%s)" %
          (len(f_problems), "" if not f_problems else "; first: %s" % (f_problems[0],)))

    # loud report: the fallback list must be EMPTY for full texture injection
    fallback = report.get("font_fallbacks")
    check(isinstance(fallback, list) and not fallback,
          "F8: font loud-report fallback list present and empty — every font "
          "took the texture-font path (got %r)" % fallback)

    # F9: ascenderOffset emission correctness per font. The tree font jsons
    # DROP this field — the SplitGM details files are the only extraction
    # artifact carrying it, and vertical text positioning fidelity depends
    # on it (review I1a). Ground truth: the details files themselves.
    import fonts as _fonts_mod
    offsets = _fonts_mod.details_ascender_offsets()
    check(len(offsets) == 14,
          "F9a: all 14 fonts have ascenderOffset ground truth in the SplitGM "
          "details files (got %d)" % len(offsets))
    ao_problems = []
    for name in font_names:
        yy_path = os.path.join(YYP, "fonts", name, name + ".yy")
        if not os.path.isfile(yy_path):
            continue
        yy = parse_lenient(yy_path)
        want = offsets.get(name, 0)
        got = yy.get("ascenderOffset")
        if got != want:
            ao_problems.append((name, "ascenderOffset %r != details %r" % (got, want)))
    check(not ao_problems,
          "F9b: every font .yy emits the details-file ascenderOffset verbatim "
          "(%d problems%s)" %
          (len(ao_problems), "" if not ao_problems else "; first: %s" % ao_problems[0]))
    nonzero = sorted(n for n, v in offsets.items() if v)
    check(nonzero == ["fnt_eb", "fnt_fixed", "fnt_past", "fnt_past2", "fnt_suomi_12"],
          "F9c: extraction ascenderOffset nonzero set is the controller-pinned "
          "5 fonts (got %s)" % nonzero)

    # F10: comparator full-field coverage — the pure per-font comparison
    # function must (1) produce zero divergences for a faithful synthetic
    # entry and (2) detect a tamper in EVERY compared field. Unit-level
    # coverage; integration proof is the artifact run itself.
    sys.path.insert(0, os.path.join(REPO, "tools", "verify"))
    import importlib.util as _ilu
    spec = _ilu.spec_from_file_location(
        "compare_assetsummary", os.path.join(REPO, "tools", "verify", "compare_assetsummary.py"))
    ca = _ilu.module_from_spec(spec)
    spec.loader.exec_module(ca)

    meta = json.load(open(os.path.join(TREE, "fonts", "fnt_eb.json"), encoding="utf-8"))
    rows = glyph_rows("fnt_eb")
    chars = sorted(r["character"] for r in rows)
    faithful = {
        "displayName": meta["displayName"],
        "emSize": str(float(meta["emSize"])),
        "bold": meta["bold"], "italic": meta["italic"],
        "charset": meta["charset"], "antiAliasing": meta["antiAliasing"],
        "scaleX": meta["scaleX"], "scaleY": meta["scaleY"],
        "ascender": meta["ascender"],
        "ascenderOffset": offsets["fnt_eb"],
        "sdfSpread": 0, "lineHeight": 0,
        "rangeStart": chars[0], "rangeEnd": chars[-1],
        "glyphCount": len(rows),
        "glyphs": [dict(r) for r in rows],
        "textureWidth": meta["texture"]["boundingWidth"],
        "textureHeight": meta["texture"]["boundingHeight"],
    }
    base_divs = ca.font_field_divergences(meta, rows, dict(faithful),
                                          ascender_offset=offsets["fnt_eb"])
    check(not base_divs,
          "F10a: comparator produces zero divergences for a faithful entry "
          "(got %s)" % (base_divs or "none"))
    tamper_fields = ["displayName", "emSize", "bold", "italic", "charset",
                     "antiAliasing", "scaleX", "scaleY", "ascender",
                     "ascenderOffset", "sdfSpread", "lineHeight",
                     "rangeStart", "rangeEnd", "glyphCount",
                     "textureWidth", "textureHeight"]
    undetected = []
    for field in tamper_fields:
        tampered = dict(faithful)
        v = tampered[field]
        if isinstance(v, bool):
            tampered[field] = not v
        elif isinstance(v, str):
            tampered[field] = v + "X"
        else:
            tampered[field] = (v or 0) + 1
        divs = ca.font_field_divergences(meta, rows, tampered,
                                         ascender_offset=offsets["fnt_eb"])
        # the texture dims divergence is labeled "texture dims" covering both
        # width and height in one comparison
        if field.startswith("texture"):
            hit = any("texture" in d.lower() for d in divs)
        else:
            hit = any(field.lower() in d.lower() for d in divs)
        if not hit:
            undetected.append(field)
    check(not undetected,
          "F10b: comparator detects a tamper in every compared field "
          "(undetected: %s)" % (undetected or "none"))
    # glyph-table tamper: one glyph x coordinate off by one
    tampered = dict(faithful)
    tampered["glyphs"] = [dict(r) for r in rows]
    tampered["glyphs"][5]["x"] += 1
    divs = ca.font_field_divergences(meta, rows, tampered,
                                     ascender_offset=offsets["fnt_eb"])
    check(any("glyph" in d.lower() for d in divs),
          "F10c: comparator detects a single-glyph table tamper (got %s)" % (divs or "none"))

    # ==================================================================
    # K. font kerning pairs (task T8-kerning)
    #
    # Donor FONT-chunk truth: ONLY fnt_times carries kerning — 79 pairs
    # across 24 glyphs, every amount -1, every pair referencing glyphs
    # present in the font's own glyph table (census 2026-11-28,
    # out/kern/original-assetsummary.json). The extraction chain provably
    # never carried kerning (ExportFonts_hardcoded.csx emits only glyph
    # xywh/shift/offset), so the canonical substrate is the donor-decoded
    # tree artifact tree/fontkerning.json — same role as
    # tree/roomcreationorder.json (T7-order precedent).
    # ==================================================================

    # ---- K1: tree/fontkerning.json artifact shape + census invariants ----
    fk_path = os.path.join(TREE, "fontkerning.json")
    check(os.path.isfile(fk_path),
          "K1a: tree/fontkerning.json exists (run enrich_font_kerning)")
    fk = {}
    if os.path.isfile(fk_path):
        fk = json.load(open(fk_path, encoding="utf-8"))
        fk_fonts = fk.get("fonts") or {}
        check(sorted(fk_fonts) == font_names,
              "K1b: fontkerning.json covers exactly the 14 tree fonts "
              "(kerning-free fonts carry empty pair lists — explicit, never absent)")
        times_pairs = (fk_fonts.get("fnt_times") or {}).get("pairs") or []
        check(len(times_pairs) == 79,
              "K1c: fnt_times carries exactly 79 kerning pairs (donor census) "
              "(got %d)" % len(times_pairs))
        check(len(set((fk_fonts.get("fnt_times") or {}).get("kerningGlyphs") or [])) == 24,
              "K1d: fnt_times kerning spans exactly 24 distinct first-glyphs "
              "(donor census) (got %d)" % len(set((fk_fonts.get("fnt_times") or {}).get("kerningGlyphs") or [])))
        check(all(p["amount"] == -1 for p in times_pairs),
              "K1e: every fnt_times kerning amount is -1 (donor census)")
        check(all(not (fk_fonts.get(n) or {}).get("pairs") for n in font_names if n != "fnt_times"),
              "K1f: all 13 other fonts carry zero kerning pairs (donor census)")
        # canonical ordering + uniqueness inside the artifact itself
        keys = [(p["first"], p["second"]) for p in times_pairs]
        check(len(keys) == len(set(keys)),
              "K1g: no duplicate (first,second) pair keys in the artifact")
        check(keys == sorted(keys),
              "K1h: artifact pairs are canonically ordered (sorted first-then-second)")

    # ---- K2/K3: .yy emission — kerningPairs transposed per the probe-proven
    # compiler orientation + applyKerning ----
    kern_problems = []
    fk_fonts = (fk.get("fonts") or {})
    for name in font_names:
        yy_path = os.path.join(YYP, "fonts", name, name + ".yy")
        if not os.path.isfile(yy_path):
            continue
        yy = parse_lenient(yy_path)
        want_pairs = (fk_fonts.get(name) or {}).get("pairs") or []
        got = yy.get("kerningPairs")
        if got is None:
            kern_problems.append((name, "kerningPairs key missing"))
            continue
        # .yy shape: list of {amount, first, second} dicts
        shape_bad = [p for p in got
                     if not isinstance(p, dict)
                     or sorted(p.keys()) != ["amount", "first", "second"]]
        if shape_bad:
            kern_problems.append((name, "kerningPairs entries not {amount,first,second}: %s"
                                  % (shape_bad[0],)))
        # ORIENTATION (compile-probe-proven, out/igor-t8kern): the compiler maps
        # .yy (first=f, second=s) to chunk pair (glyph=s, entry=f). The artifact
        # stores donor CHUNK truth, so correct emission is TRANSPOSED — .yy
        # first = artifact second, .yy second = artifact first. Comparing .yy
        # content therefore transposes it back into chunk space.
        canon = sorted(((p.get("second"), p.get("first"), p.get("amount")) for p in got))
        want_canon = sorted(((p["first"], p["second"], p["amount"]) for p in want_pairs))
        if canon != want_canon:
            kern_problems.append((name, "kerningPairs (transposed to chunk space) %d entries != artifact %d"
                                  % (len(got), len(want_pairs))))
        # canonical emission order: sorted by the emitted (.yy) keys
        order_keys = [(p.get("first"), p.get("second")) for p in got]
        if order_keys != sorted(order_keys):
            kern_problems.append((name, "kerningPairs emission order not canonical"))
        # orientation pin: the exact transposition — a specific donor pair
        if name == "fnt_times" and want_pairs:
            donor_pair = (44, 70, -1)  # comma-glyph + entry 'F' — kern "F,"
            emitted = {(p.get("first"), p.get("second"), p.get("amount")) for p in got}
            if (donor_pair[1], donor_pair[0], donor_pair[2]) not in emitted:
                kern_problems.append((name, "orientation broken: .yy must emit (70,44,-1) "
                                      "for donor chunk pair (44,70,-1) — compile probe "
                                      "proved the compiler transposes"))
            if donor_pair in emitted:
                kern_problems.append((name, "untransposed emission regressed: .yy carries "
                                      "the donor pair verbatim — would compile to the "
                                      "transposed chunk (probe-proven loss)"))
        # the applyKerning contract: 1 exactly when the font carries pairs
        want_apply = 1 if want_pairs else 0
        if yy.get("applyKerning") != want_apply:
            kern_problems.append((name, "applyKerning %r != %r (pairs: %d)"
                                  % (yy.get("applyKerning"), want_apply, len(want_pairs))))
    check(not kern_problems,
          "K2+K3: every font .yy emits the artifact kerningPairs transposed "
          "(probe-proven compiler orientation — compiled chunk then reproduces "
          "the donor verbatim), canonical order, {amount,first,second} shape, "
          "applyKerning 1 exactly on kerning-bearing fonts (%d problems%s)" %
          (len(kern_problems), "" if not kern_problems else "; first: %s" % (kern_problems[0],)))

    # ---- K4: comparator kerning coverage — faithful zero, every tamper caught ----
    if (fk_fonts.get("fnt_times") or {}).get("pairs"):
        times_meta = json.load(open(os.path.join(TREE, "fonts", "fnt_times.json"), encoding="utf-8"))
        times_rows = glyph_rows("fnt_times")
        times_kern = fk_fonts["fnt_times"]["pairs"]
        times_chars = sorted(r["character"] for r in times_rows)
        tf_faithful = {
            "displayName": times_meta["displayName"],
            "emSize": str(float(times_meta["emSize"])),
            "bold": times_meta["bold"], "italic": times_meta["italic"],
            "charset": times_meta["charset"], "antiAliasing": times_meta["antiAliasing"],
            "scaleX": times_meta["scaleX"], "scaleY": times_meta["scaleY"],
            "ascender": times_meta["ascender"],
            "ascenderOffset": offsets["fnt_times"],
            "sdfSpread": 0, "lineHeight": 0,
            "rangeStart": times_chars[0], "rangeEnd": times_chars[-1],
            "glyphCount": len(times_rows),
            "glyphs": [dict(r) for r in times_rows],
            "textureWidth": times_meta["texture"]["boundingWidth"],
            "textureHeight": times_meta["texture"]["boundingHeight"],
            "kerningPairs": [dict(p) for p in times_kern],
        }
        k_divs = ca.font_field_divergences(times_meta, times_rows, dict(tf_faithful),
                                           ascender_offset=offsets["fnt_times"],
                                           kerning_pairs=times_kern)
        check(not k_divs,
              "K4a: comparator zero-divergent for a faithful kerning-bearing entry "
              "(got %s)" % (k_divs or "none"))

        def kern_divs(mutated, truth=None):
            entry = dict(tf_faithful)
            entry["glyphs"] = [dict(r) for r in times_rows]
            if mutated is not None:
                entry["kerningPairs"] = mutated
            return ca.font_field_divergences(times_meta, times_rows, entry,
                                             ascender_offset=offsets["fnt_times"],
                                             kerning_pairs=times_kern if truth is None else truth)

        # tamper 1: one pair missing
        d1 = kern_divs([dict(p) for p in times_kern[:-1]])
        check(any("kern" in d.lower() for d in d1),
              "K4b: comparator detects a dropped kerning pair (got %s)" % (d1 or "none"))
        # tamper 2: amount flipped
        t2 = [dict(p) for p in times_kern]
        t2[0]["amount"] = -7
        d2 = kern_divs(t2)
        check(any("kern" in d.lower() for d in d2),
              "K4c: comparator detects a revalued kerning amount (got %s)" % (d2 or "none"))
        # tamper 3: extra pair injected
        t3 = [dict(p) for p in times_kern] + [{"first": 65, "second": 66, "amount": -1}]
        d3 = kern_divs(t3)
        check(any("kern" in d.lower() for d in d3),
              "K4d: comparator detects an injected kerning pair (got %s)" % (d3 or "none"))
        # tamper 4: pairs dropped entirely (empty list — the T8 regression itself)
        d4 = kern_divs([])
        check(any("kern" in d.lower() for d in d4),
              "K4e: comparator detects the wholesale kerning loss "
              "(the original T8 regression) (got %s)" % (d4 or "none"))
        # tamper 5: order permutation must NOT diverge (canonical comparison)
        t5 = list(reversed([dict(p) for p in times_kern]))
        d5 = kern_divs(t5)
        check(not any("kern" in d.lower() for d in d5),
              "K4f: comparator is order-insensitive (canonical multiset comparison) "
              "(false positives: %s)" % (d5 or "none"))
        # legacy dump without kerning keys: a kerning-free font stays clean
        no_kern_entry = dict(faithful)
        no_kern_entry["glyphs"] = [dict(r) for r in rows]
        d6 = ca.font_field_divergences(meta, rows, no_kern_entry,
                                       ascender_offset=offsets["fnt_eb"])
        check(not any("kern" in d.lower() for d in d6),
              "K4g: legacy dumps (no kerningPairs key) do not false-positive on "
              "kerning-free fonts (got %s)" % (d6 or "none"))

    # ---- K5: enrich_font_kerning validation semantics (pure, synthetic dumps) ----
    import importlib.util as _ilu2
    spec2 = _ilu2.spec_from_file_location(
        "enrich_font_kerning",
        os.path.join(REPO, "tools", "treebuilder", "enrich_font_kerning.py"))
    efk = _ilu2.module_from_spec(spec2)
    try:
        spec2.loader.exec_module(efk)
        efk_imported = True
    except Exception as exc:
        efk_imported = False
        bad("K5a: enrich_font_kerning import raised: %r" % exc)
    if efk_imported:
        import tempfile
        tmpd = tempfile.mkdtemp(prefix="kerning-enrich-test-")
        # synthetic tree: two fonts with small glyph tables
        stree = os.path.join(tmpd, "tree")
        os.makedirs(os.path.join(stree, "fonts"))
        syn_fonts = {
            "fa": {"chars": [32, 65, 84]},
            "fb": {"chars": [32, 66]},
        }
        for fname, spec_f in syn_fonts.items():
            with open(os.path.join(stree, "fonts", fname + ".json"), "w") as fh:
                json.dump({"name": fname}, fh)
            with open(os.path.join(stree, "fonts", "glyphs_%s.csv" % fname), "w") as fh:
                fh.write("character;x;y;w;h;shift;offset\n")
                for c in spec_f["chars"]:
                    fh.write("%d;0;0;5;8;5;0\n" % c)

        def syn_dump(pairs_by_font):
            fonts = []
            for fname in sorted(syn_fonts):
                fonts.append({
                    "name": fname,
                    "glyphs": [{"character": c} for c in syn_fonts[fname]["chars"]],
                    "kerningPairs": [dict(p) for p in pairs_by_font.get(fname, [])],
                })
            dp = os.path.join(tmpd, "dump.json")
            with open(dp, "w") as fh:
                json.dump({"fonts": fonts}, fh)
            return dp

        good_pairs = {"fa": [{"first": 32, "second": 65, "amount": -1},
                              {"first": 65, "second": 84, "amount": -1}]}
        outp = os.path.join(tmpd, "fontkerning.json")
        try:
            stats = efk.enrich(syn_dump(good_pairs), stree, outp)
            doc = json.load(open(outp))
            ok_shape = (sorted(doc.get("fonts") or {}) == ["fa", "fb"]
                        and doc["fonts"]["fa"]["pairs"] == sorted(good_pairs["fa"],
                                                                  key=lambda p: (p["first"], p["second"]))
                        and doc["fonts"]["fb"]["pairs"] == [])
            check(ok_shape and stats.get("fonts_with_kerning") == ["fa"],
                  "K5a: clean dump enriches — both fonts present, pairs canonical, "
                  "kerning-free font explicit-empty")
        except Exception as exc:
            bad("K5a: clean dump enrich raised: %r" % exc)

        def must_refuse(label, pairs_by_font):
            refused = False
            try:
                efk.enrich(syn_dump(pairs_by_font), stree,
                           os.path.join(tmpd, "should-not-write.json"))
            except Exception:
                refused = True
            check(refused, "K5-%s: corrupt dump refused fail-closed" % label)

        must_refuse("b-dup", {"fa": [{"first": 32, "second": 65, "amount": -1},
                                      {"first": 32, "second": 65, "amount": -2}]})
        # dangling pairs: NOT refused — dropped + reported (brief: report,
        # don't force). The dropped pairs must land in the artifact's
        # danglingDropped section and the stats, and the surviving pairs
        # must still enrich.
        dangling_stats = efk.enrich(
            syn_dump({"fa": [{"first": 999, "second": 65, "amount": -1},
                             {"first": 32, "second": 999, "amount": -1},
                             {"first": 32, "second": 65, "amount": -1}]}),
            stree, os.path.join(tmpd, "dangling.json"))
        ddoc = json.load(open(os.path.join(tmpd, "dangling.json")))
        surv = ddoc["fonts"]["fa"]["pairs"]
        dropped = (ddoc.get("danglingDropped") or {}).get("fa") or []
        check(surv == [{"first": 32, "second": 65, "amount": -1}]
              and len(dropped) == 2 and dangling_stats.get("dangling_dropped") == 2,
              "K5-cd: dangling pairs dropped+reported, clean pairs survive — "
              "never forced, never silent (surviving %d, dropped %d)" % (len(surv), len(dropped)))
        # missing font in dump: dump must cover every tree font
        def missing_font_dump():
            fonts = [{"name": "fa", "glyphs": [{"character": c} for c in syn_fonts["fa"]["chars"]],
                      "kerningPairs": []}]
            dp = os.path.join(tmpd, "dump-missing.json")
            with open(dp, "w") as fh:
                json.dump({"fonts": fonts}, fh)
            return dp
        refused = False
        try:
            efk.enrich(missing_font_dump(), stree, os.path.join(tmpd, "x.json"))
        except Exception:
            refused = True
        check(refused, "K5-e: dump missing a tree font refused fail-closed")

    # ---- K6: donor-dump regression — the live original asset summary must
    # reproduce the artifact contents verbatim (self-authenticating chain:
    # donor FONT chunk -> csx decode -> artifact) ----
    donor_summary = os.path.join(REPO, "out", "kern", "original-assetsummary.json")
    if os.path.isfile(donor_summary) and fk_fonts:
        ds = json.load(open(donor_summary, encoding="utf-8"))
        ds_fonts = {f["name"]: f for f in ds.get("fonts", [])}
        reg_problems = []
        for name in font_names:
            df = ds_fonts.get(name)
            if df is None:
                reg_problems.append((name, "absent from donor dump"))
                continue
            got = sorted(((p["first"], p["second"], p["amount"]) for p in (df.get("kerningPairs") or [])))
            want = sorted(((p["first"], p["second"], p["amount"]) for p in (fk_fonts.get(name) or {}).get("pairs") or []))
            if got != want:
                reg_problems.append((name, "donor dump pairs %d != artifact %d" % (len(got), len(want))))
        check(not reg_problems,
              "K6: tree/fontkerning.json == the live donor FONT-chunk decode verbatim "
              "for all 14 fonts (%d problems%s)" %
              (len(reg_problems), "" if not reg_problems else "; first: %s" % (reg_problems[0],)))
    else:
        if not os.path.isfile(donor_summary):
            bad("K6: donor kerning census dump missing: %s — re-run ExportAssetSummary.csx" % donor_summary)

    # ---- K7: build report visibility ----
    fkrep = report.get("font_kerning")
    check(isinstance(fkrep, dict) and fkrep.get("pairs_emitted") == 79,
          "K7: build report font_kerning.pairs_emitted == 79 (got %r)" % (fkrep,))

    # ==================================================================
    # S. steamworks stub — census completeness
    # ==================================================================
    census = steam_census_tokens()
    fixture_path = os.path.join(SDD, "t6-steam-census.json")
    if os.path.isfile(fixture_path):
        fixture = json.load(open(fixture_path, encoding="utf-8"))
        fixture_syms = set(fixture["symbols"].keys())
        check(census == fixture_syms,
              "S0: live grep census == controller fixture census (%d symbols)" % len(census))
    else:
        bad("S0: controller census fixture missing: %s" % fixture_path)

    ext_dir = os.path.join(YYP, "extensions", "SteamworksStub")
    ext_yy_path = os.path.join(ext_dir, "SteamworksStub.yy")
    check(os.path.isfile(ext_yy_path),
          "S1: extensions/SteamworksStub/SteamworksStub.yy exists")
    if os.path.isfile(ext_yy_path):
        yy = parse_lenient(ext_yy_path)
        check(yy.get("resourceType") == "GMExtension" and str(yy.get("resourceVersion")) == "2.0",
              "S1b: extension .yy is GMExtension rv2.0")
        check("$GMExtension" in yy and "%Name" in yy,
              "S1c: extension .yy carries modern $GMExtension/%Name keys")
        declared = set()
        gml_files = []
        for fobj in yy.get("files") or []:
            if str(fobj.get("filename", "")).endswith(".gml"):
                gml_files.append(fobj)
                for fn in fobj.get("functions") or []:
                    declared.add(fn.get("name"))
        check(bool(gml_files), "S2: extension declares at least one .gml file entry")
        missing_decl = sorted(census - declared)
        check(not missing_decl,
              "S3: every census token declared as a GMExtensionFunction "
              "(missing: %s)" % (missing_decl or "none"))
        # no-op deterministic-return check on the GML source itself
        if gml_files:
            gml_path = os.path.join(ext_dir, gml_files[0]["filename"])
            check(os.path.isfile(gml_path),
                  "S4: extension gml file exists on disk")
            if os.path.isfile(gml_path):
                src = open(gml_path, encoding="utf-8").read()
                # extension gml files use the legacy `#define <name>` block
                # syntax (the compile-proven modern convention — NOGX,
                # Pixel-Composer, ZipWriter all ship it in 2024-era projects)
                defined = set(re.findall(r"^#define\s+(steam_\w+)\s*$", src, re.M))
                missing_def = sorted(census - defined)
                check(not missing_def,
                      "S5: every census token defined as a #define block "
                      "(missing: %s)" % (missing_def or "none"))
                # deterministic failure semantics — per-block body inspection:
                # a #define block runs from its header to the next #define or EOF
                sem_problems = []
                blocks = {}
                headers = list(re.finditer(r"^#define\s+(\w+)\s*$", src, re.M))
                for i, h in enumerate(headers):
                    end = headers[i + 1].start() if i + 1 < len(headers) else len(src)
                    blocks[h.group(1)] = src[h.end():end]
                for tok in sorted(census):
                    body = blocks.get(tok)
                    if body is None:
                        sem_problems.append((tok, "no #define block"))
                        continue
                    if re.search(r"\breturn\s+false\b", body):
                        continue  # boolean-failure semantics
                    if re.search(r"^\s*return\s*;\s*$", body.strip(), re.M) or \
                            body.strip() == "return":
                        continue  # explicit no-op void
                    sem_problems.append((tok, "no deterministic failure return"))
                check(not sem_problems,
                      "S6: every stub is a no-op returning deterministic failure "
                      "semantics (%d problems%s)" %
                      (len(sem_problems), "" if not sem_problems
                       else "; first: %s" % sem_problems[0]))
                # steam_initialised specifically: false semantics (boot path)
                check("steam_initialised" in blocks
                      and re.search(r"\breturn\s+false\b", blocks["steam_initialised"]),
                      "S6b: steam_initialised() returns false — steam never active "
                      "in the recomp build")
        # argument counts match the original extension metadata
        meta_path = os.path.join(TREE, "extensions", "steamworks.json")
        meta = json.load(open(meta_path, encoding="utf-8"))
        argcounts = {}
        for fobj in meta["files"]:
            for fn in fobj.get("functions", []):
                if fn["name"] in census:
                    argcounts[fn["name"]] = fn["argumentCount"]
        argc_problems = []
        if os.path.isfile(gml_path):
            # arity evidence in the legacy #define convention: a stub taking
            # N arguments references argument[0]..argument[N-1] — the highest
            # argument index + 1 must equal the original dll metadata count.
            blocks2 = {}
            headers = list(re.finditer(r"^#define\s+(\w+)\s*$", src, re.M))
            for i, h in enumerate(headers):
                end = headers[i + 1].start() if i + 1 < len(headers) else len(src)
                blocks2[h.group(1)] = src[h.end():end]
            for tok, want in sorted(argcounts.items()):
                body = blocks2.get(tok, "")
                idxs = [int(x) for x in re.findall(r"\bargument\[(\d+)\]", body)]
                if not idxs:
                    idxs = [-1] if re.search(r"\bargument\b(?!\s*\[)", body) else []
                got = (max(idxs) + 1) if idxs else 0
                if got != want:
                    argc_problems.append((tok, "arity evidence %d != original %d" % (got, want)))
        check(len(argcounts) == len(census),
              "S7: original extension metadata covers every census token "
              "(%d/%d)" % (len(argcounts), len(census)))
        check(not argc_problems,
              "S8: stub function arities match the original Steamworks_x64.dll "
              "metadata (%d mismatches%s)" %
              (len(argc_problems), "" if not argc_problems
               else "; first: %s" % argc_problems[0]))

    # ==================================================================
    # R. registration — yyp resources, resource_order, folders, report
    # ==================================================================
    yyp = parse_lenient(os.path.join(YYP, "void_stranger.yyp"))
    res = {}
    for r in yyp.get("resources", []):
        rid = r.get("id") or {}
        res[rid.get("name")] = rid.get("path")
    reg_problems = []
    for name in shader_names:
        want = "shaders/%s/%s.yy" % (name, name)
        if res.get(name) != want:
            reg_problems.append((name, "shader resource missing/mispathed: %s" % res.get(name)))
    for name in font_names:
        want = "fonts/%s/%s.yy" % (name, name)
        if res.get(name) != want:
            reg_problems.append((name, "font resource missing/mispathed: %s" % res.get(name)))
    if res.get("SteamworksStub") != "extensions/SteamworksStub/SteamworksStub.yy":
        reg_problems.append(("SteamworksStub", "extension resource missing/mispathed: %s"
                             % res.get("SteamworksStub")))
    # every registered path resolves on disk
    for name, rel in list(res.items()):
        if rel and (rel.startswith("fonts/") or rel.startswith("shaders/")
                    or rel.startswith("extensions/")):
            if not os.path.isfile(os.path.join(YYP, rel)):
                reg_problems.append((name, "registered path missing on disk: %s" % rel))
    check(not reg_problems,
          "R1: all 14 fonts + 7 shaders + SteamworksStub registered in .yyp "
          "resources with resolvable paths (%d problems%s)" %
          (len(reg_problems), "" if not reg_problems else "; first: %s" % reg_problems[0]))

    ro = parse_lenient(os.path.join(YYP, "void_stranger.resource_order"))
    ro_names = set(e.get("name") for e in ro.get("ResourceOrderSettings", []))
    ro_missing = [n for n in font_names + shader_names + ["SteamworksStub"]
                  if n not in ro_names]
    check(not ro_missing,
          "R2: all injected resources in resource_order (missing: %s)"
          % (ro_missing or "none"))
    folder_names = set()
    for fobj in yyp.get("Folders", []):
        folder_names.add(fobj.get("name"))
    for want in ("Fonts", "Shaders", "Extensions"):
        check(want in folder_names,
              "R3: %s GMFolder registered in .yyp Folders" % want)
    fos_names = set(e.get("name") for e in ro.get("FolderOrderSettings", []))
    fos_missing = [w for w in ("Fonts", "Shaders", "Extensions") if w not in fos_names]
    check(not fos_missing,
          "R3b: Fonts/Shaders/Extensions in FolderOrderSettings (missing: %s)"
          % (fos_missing or "none"))

    check(report.get("fonts_injected") == 14,
          "R4: build report fonts_injected == 14 (got %r)" % report.get("fonts_injected"))
    check(report.get("shaders_injected") == 7,
          "R5: build report shaders_injected == 7 (got %r)" % report.get("shaders_injected"))
    check(report.get("steam_stubs") == len(census),
          "R6: build report steam_stubs == census size %d (got %r)"
          % (len(census), report.get("steam_stubs")))
    check(report.get("backgrounds_injected") == 0,
          "R7: build report backgrounds_injected == 0 — the documented "
          "zero-work outcome (got %r)" % report.get("backgrounds_injected"))
    check(not report.get("unmapped"),
          "R8: zero unmapped entries in the build report (got %d%s)"
          % (len(report.get("unmapped") or []),
             "" if not report.get("unmapped")
             else "; first: %s" % (report["unmapped"][0],)))

    # ==================================================================
    for line in evidence:
        print(line)
    print()
    if failures:
        print("FAIL — %d failure(s), evidence lines: %d" % (len(failures), len(evidence)))
        return 1
    print("PASS — evidence lines: %d, failures: 0" % len(evidence))
    return 0


if __name__ == "__main__":
    sys.exit(main())
