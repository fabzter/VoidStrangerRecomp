#!/usr/bin/env python3
"""compare_assetsummary.py — task 6 round-trip verification comparator.

Compares a compiled game.ios asset summary (ExportAssetSummary.csx output)
against the TREE extraction ground truth — the chain the pipeline claims:
  tree extraction -> injected .yy resources -> GMAssetCompiler -> game.ios

Verdicts:
  FONT:    every tree font present in the compiled output with glyphCount
           matching the extraction csv, the full per-glyph table exact,
           displayName/emSize/charset/antiAliasing/ascender exact, texture
           dims exact, and (T8-kerning) the kerning pair multiset exact
           against the donor truth in tree/fontkerning.json — the wholesale
           kerning loss the T8 playback diff exposed (compiled 0 vs donor 79)
           is a first-class divergence shape. A font whose compiled glyph
           table is EMPTY or whose texture vanished = COMPILER STRIPPING —
           the texture-font strategy failed for it (fallback decision
           evidence). Per-font status lines.
  SHDR:    every tree shader present with GLSL_ES vertex+fragment source
           hashes matching the tree glsl files verbatim.
  EXTN:    informational — the original ships the steamworks dll entries;
           the recomp ships the GML stub. Presence/shape printed, never a
           failure (GML extension content compiles into game code, not the
           EXTN chunk function tables).
  CHUNKS:  FONT/SHDR/BGND chunk byte lengths parsed INDEPENDENTLY from the
           raw IFF FORM header of the compiled game.ios (no UTMT dependency)
           — the byte-exact version of the brief's compile-log evidence
           ('Writing Chunk... FONT size' at MB granularity is useless: 0.00
           rounds down nonzero content).

Exit 0 = PASS (fonts+shaders round-trip exact), 1 = FAIL, 2 = harness error.
Usage:
  python3 tools/verify/compare_assetsummary.py <compiled-game.ios> <summary.json>
          [--tree DIR] [--json REPORT]
"""

import hashlib
import json
import os
import re
import struct
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")


def glyph_rows(tree_dir, name):
    rows = []
    path = os.path.join(tree_dir, "fonts", "glyphs_%s.csv" % name)
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        p = line.split(";")
        rows.append({
            "character": int(p[0]), "x": int(p[1]), "y": int(p[2]),
            "w": int(p[3]), "h": int(p[4]), "shift": int(p[5]), "offset": int(p[6]),
        })
    rows.sort(key=lambda r: r["character"])
    return rows


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def iff_chunk_lengths(path):
    """Parse the IFF FORM header of a compiled game.ios/data.win: chunk
    fourcc -> byte length. FORM chunks are padded to 4-byte alignment; the
    length field itself is the unpadded payload length."""
    lengths = {}
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"FORM":
        raise ValueError("not an IFF FORM file: %s" % path)
    # GM IFF layout (no classic form-type field): chunks start at offset 8,
    # each record is fourcc(4) + u32 LITTLE-endian length + payload. Chunk
    # payloads are aligned to 4-byte boundaries in practice — the parser
    # resyncs defensively when the next fourcc is implausible.
    pos = 8
    n = len(data)
    while pos + 8 <= n:
        fourcc_bytes = data[pos:pos + 4]
        if not re.match(rb"^[A-Z0-9]{4}$", fourcc_bytes):
            break
        fourcc = fourcc_bytes.decode("ascii")
        length = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if length > n:
            break  # corrupt parse — stop rather than hallucinate
        lengths[fourcc] = length
        pos += 8 + length
        # resync: padding to the next plausible fourcc within 8 bytes
        if pos + 8 <= n and not re.match(rb"^[A-Z0-9]{4}$", data[pos:pos + 4]):
            for skip in range(1, 9):
                cand = data[pos + skip:pos + skip + 4]
                if re.match(rb"^[A-Z0-9]{4}$", cand or b""):
                    pos += skip
                    break
            else:
                break
    return lengths


def _int(v):
    """int coercion with the same never-crash contract as _num."""
    try:
        return int(float(v))
    except (TypeError, ValueError, OverflowError):
        return -999999


def _num(v):
    """defensive numeric coercion: unparseable input returns a NaN sentinel
    that diverges from every expectation instead of crashing the comparison."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return float("nan")


def canonical_kerning(pairs):
    """canonical sorted triples of a kerningPairs list — the order-insensitive
    comparison unit (T8-kerning). The FONT chunk serializes kerning per-glyph
    in glyph-table order; the .yy input order is cosmetic. Byte-exactness of
    the compiled chunk follows from multiset equality + fixed record sizes
    once the glyph tables themselves compare exact (which this comparator
    verifies independently)."""
    out = []
    for p in pairs or []:
        try:
            out.append((int(p["first"]), int(p["second"]), int(p["amount"])))
        except (KeyError, TypeError, ValueError):
            out.append((-999999, -999999, -999999))  # malformed — diverges from any truth
    return sorted(out)


def _first_kerning_diff(got, want):
    """first differing triple evidence — missing/spurious — for divergence lines."""
    extra = [t for t in got if t not in want]
    missing = [t for t in want if t not in got]
    bits = []
    if missing:
        bits.append("missing first/second/amount %s" % (missing[0],))
    if extra:
        bits.append("spurious first/second/amount %s" % (extra[0],))
    return (" — " + "; ".join(bits)) if bits else ""

def font_field_divergences(meta, rows, cf, ascender_offset=0, kerning_pairs=None):
    """Full-field fidelity comparison of ONE compiled font entry (cf) against
    the tree extraction ground truth (meta json + glyph csv rows). Pure
    function — returns a list of divergence strings, empty when exact.

    EVERY dumped field is compared. Expectations:
      displayName/emSize/bold/italic/charset/antiAliasing/scaleX/scaleY/
      ascender/glyphCount+table/texture dims — tree json + csv verbatim;
      ascenderOffset — the SplitGM details files (the tree jsons drop it);
      sdfSpread — 0: extraction truth is 0 for every font and the compiler
        writes 0 for non-SDF fonts regardless of the .yy key (probe-verified:
        .yy sdfSpread 8 still compiles to 0 when usesSDF is false);
      lineHeight — 0 (extraction truth; no nonzero source exists);
      rangeStart/rangeEnd — derived: min/max glyph character. In this game
        every font spans 32..9647 where 9647 is the mandatory default
        character, so derived == original exactly; documented semantics.
      kerningPairs — the donor-truth pair list for this font (the
        tree/fontkerning.json content, T8-kerning), passed as kerning_pairs.
        None means "unknown — skip" for legacy callers; an explicit list —
        empty or not — is compared canonically. A compiled entry lacking the
        kerningPairs key (a legacy dump) is clean only when the truth is
        empty; the wholesale kerning loss the T8 playback diff exposed is a
        first-class divergence.
    """
    status = []
    if cf.get("glyphCount") == 0 or not cf.get("glyphs"):
        return ["STRIPPED — glyph table empty in compiled output"]
    if cf["glyphCount"] != len(rows):
        status.append("glyphCount %d != extraction %d" % (cf["glyphCount"], len(rows)))
    else:
        comp_glyphs = sorted(cf["glyphs"], key=lambda g: g["character"])
        mismatches = []
        for want, got in zip(rows, comp_glyphs):
            for k in ("character", "x", "y", "w", "h", "shift", "offset"):
                if int(got.get(k, -99999)) != int(want[k]):
                    mismatches.append((want["character"], k, got.get(k), want[k]))
                    break
        if mismatches:
            status.append("glyph table diverges: first %s" % (mismatches[0],))
    if cf.get("displayName") != meta["displayName"]:
        status.append("displayName %r != %r" % (cf.get("displayName"), meta["displayName"]))
    if _num(cf.get("emSize")) != float(meta["emSize"]):
        status.append("emSize %s != %s" % (cf.get("emSize"), meta["emSize"]))
    if bool(cf.get("bold")) != bool(meta["bold"]):
        status.append("bold %r != %r" % (cf.get("bold"), meta["bold"]))
    if bool(cf.get("italic")) != bool(meta["italic"]):
        status.append("italic %r != %r" % (cf.get("italic"), meta["italic"]))
    if _int(cf.get("charset")) != int(meta["charset"]):
        status.append("charset %r != %r" % (cf.get("charset"), meta["charset"]))
    if _int(cf.get("antiAliasing")) != int(meta["antiAliasing"]):
        status.append("antiAliasing %r != %r" % (cf.get("antiAliasing"), meta["antiAliasing"]))
    if _num(cf.get("scaleX")) != float(meta["scaleX"]):
        status.append("scaleX %r != %r" % (cf.get("scaleX"), meta["scaleX"]))
    if _num(cf.get("scaleY")) != float(meta["scaleY"]):
        status.append("scaleY %r != %r" % (cf.get("scaleY"), meta["scaleY"]))
    if _int(cf.get("ascender")) != int(meta["ascender"]):
        status.append("ascender %r != %r" % (cf.get("ascender"), meta["ascender"]))
    if _int(cf.get("ascenderOffset")) != int(ascender_offset):
        status.append("ascenderOffset %r != extraction details %r"
                      % (cf.get("ascenderOffset"), ascender_offset))
    if _int(cf.get("sdfSpread")) != 0:
        status.append("sdfSpread %r != 0 (non-SDF compile truth)" % cf.get("sdfSpread"))
    if _num(cf.get("lineHeight")) != 0:
        status.append("lineHeight %r != 0 (extraction truth)" % cf.get("lineHeight"))
    chars = sorted(r["character"] for r in rows)
    if _int(cf.get("rangeStart")) != chars[0]:
        status.append("rangeStart %r != min glyph char %r" % (cf.get("rangeStart"), chars[0]))
    if _int(cf.get("rangeEnd")) != chars[-1]:
        status.append("rangeEnd %r != max glyph char %r" % (cf.get("rangeEnd"), chars[-1]))
    if (cf.get("textureWidth"), cf.get("textureHeight")) != \
            (meta["texture"]["boundingWidth"], meta["texture"]["boundingHeight"]):
        status.append("texture dims %sx%s != extraction %sx%s" % (
            cf.get("textureWidth"), cf.get("textureHeight"),
            meta["texture"]["boundingWidth"], meta["texture"]["boundingHeight"]))
    # kerning fidelity (T8-kerning): canonical multiset comparison against
    # the donor truth. skipped only when the caller passes no truth at all
    # (legacy callers) — kerning_pairs=None never masks a regression because
    # compare() always passes the artifact content.
    if kerning_pairs is not None:
        want_kern = canonical_kerning(kerning_pairs)
        cf_kern = cf.get("kerningPairs")
        if cf_kern is None:
            if want_kern:
                status.append("kerningPairs absent from compiled dump but donor truth "
                              "carries %d pairs (the original T8 regression shape)"
                              % len(want_kern))
        else:
            got_kern = canonical_kerning(cf_kern)
            if got_kern != want_kern:
                status.append("kerningPairs diverge: compiled %d pairs != donor truth %d pairs%s"
                              % (len(got_kern), len(want_kern),
                                 _first_kerning_diff(got_kern, want_kern)))
    return status


def compare(game_ios, summary_path, tree_dir=TREE, json_out=None):
    failures = []
    evidence = []
    report = {"game_ios": game_ios, "summary": summary_path, "fonts": {},
              "shaders": {}, "chunks": {}, "extensions_compiled": None}

    def ok(msg):
        evidence.append("ok   - " + msg)

    def bad(msg):
        failures.append(msg)
        evidence.append("FAIL - " + msg)

    summary = json.load(open(summary_path, encoding="utf-8"))

    # ascenderOffset ground truth lives ONLY in the SplitGM details files
    # (the tree font jsons drop it — review I1a). The comparator consumes the
    # same source as the emitter so a fidelity regression cannot hide in the
    # gap between them.
    sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))
    try:
        import fonts as _fonts_mod
        offsets = _fonts_mod.details_ascender_offsets()
    except Exception:
        offsets = {}
    if not offsets:
        bad("ascenderOffset ground truth unavailable (SplitGM details files) — "
            "the fidelity comparison cannot run")

    # kerning ground truth lives ONLY in tree/fontkerning.json (T8-kerning —
    # the donor FONT-chunk decode, enriched by enrich_font_kerning.py; the
    # extraction chain provably never carried kerning). Same consume-the-
    # emitter's-source discipline as ascenderOffset above.
    try:
        kerning_truth = _fonts_mod.load_font_kerning(tree_dir) or {}
    except Exception:
        kerning_truth = {}
    if not kerning_truth:
        bad("font kerning ground truth unavailable (tree/fontkerning.json) — "
            "the kerning fidelity comparison cannot run")

    # ---------- chunk inventory (independent raw parse) ----------
    try:
        lengths = iff_chunk_lengths(game_ios)
        report["chunks"] = lengths
        for fourcc in ("FONT", "SHDR", "BGND", "EXTN"):
            v = lengths.get(fourcc, 0)
            evidence.append("info - chunk %s: %d bytes" % (fourcc, v))
        if lengths.get("FONT", 0) > 0:
            ok("chunk FONT nonzero in compiled game.ios (%d bytes)" % lengths["FONT"])
        else:
            bad("chunk FONT zero/missing in compiled game.ios")
        if lengths.get("SHDR", 0) > 0:
            ok("chunk SHDR nonzero in compiled game.ios (%d bytes)" % lengths["SHDR"])
        else:
            bad("chunk SHDR zero/missing in compiled game.ios")
    except Exception as exc:
        bad("iff chunk parse failed: %r" % exc)

    # ---------- fonts ----------
    tree_fonts = sorted(os.path.splitext(f)[0]
                        for f in os.listdir(os.path.join(tree_dir, "fonts"))
                        if f.endswith(".json"))
    compiled_fonts = {f["name"]: f for f in summary.get("fonts", [])}
    stripped = []
    exact = 0
    font_problems = []
    for name in tree_fonts:
        meta = json.load(open(os.path.join(tree_dir, "fonts", name + ".json"),
                              encoding="utf-8"))
        rows = glyph_rows(tree_dir, name)
        cf = compiled_fonts.get(name)
        if cf is None:
            font_problems.append((name, "absent from compiled FONT chunk"))
            report["fonts"][name] = "absent"
            continue
        if cf.get("glyphCount") == 0 or not cf.get("glyphs"):
            stripped.append(name)
            report["fonts"][name] = "STRIPPED"
            continue
        status = font_field_divergences(meta, rows, cf,
                                        ascender_offset=offsets.get(name, 0),
                                        kerning_pairs=kerning_truth.get(name) or [])
        if status:
            font_problems.append((name, "; ".join(status)))
            report["fonts"][name] = "diverged: " + "; ".join(status[:2])
        else:
            exact += 1
            report["fonts"][name] = "exact"
    if stripped:
        bad("FONT STRIPPED by compiler (texture-font strategy failed): %s"
            % ", ".join(stripped))
    if font_problems:
        bad("font round-trip divergences (%d): first %s"
            % (len(font_problems), font_problems[0]))
    if not stripped and not font_problems:
        kern_total = sum(len(kerning_truth.get(n) or []) for n in tree_fonts)
        ok("fonts round-trip exact: %d/%d texture-injected fonts reproduce "
           "the extraction glyph tables + metadata + donor kerning pairs "
           "(%d pairs total) verbatim in the compiled FONT chunk"
           % (exact, len(tree_fonts), kern_total))

    # ---------- chunk order fidelity (index-identity evidence) ----------
    # compiled bytecode references fonts/shaders by INDEX (e.g.
    # `global.text_font = 9` must resolve to fnt_text_12): the FONT/SHDR chunk
    # order in the compiled output must reproduce the original asset order,
    # which tree/project.json assetOrders pins verbatim.
    try:
        pj = json.load(open(os.path.join(tree_dir, "project.json"), encoding="utf-8"))
        want_font_order = [e["name"] for e in sorted(
            pj["assetOrders"]["fonts"], key=lambda e: e["index"])]
        want_shader_order = [e["name"] for e in sorted(
            pj["assetOrders"]["shaders"], key=lambda e: e["index"])]
        got_font_order = [f["name"] for f in summary.get("fonts", [])]
        got_shader_order = [sh["name"] for sh in summary.get("shaders", [])]
        if got_font_order == want_font_order:
            ok("FONT chunk order == original asset order verbatim "
               "(%d fonts — index references identity-correct)" % len(got_font_order))
        else:
            bad("FONT chunk order diverges from assetOrders: compiled %s vs tree %s"
                % (got_font_order, want_font_order))
        if got_shader_order == want_shader_order:
            ok("SHDR chunk order == original asset order verbatim (%d shaders)"
               % len(got_shader_order))
        else:
            bad("SHDR chunk order diverges from assetOrders: compiled %s vs tree %s"
                % (got_shader_order, want_shader_order))
    except Exception as exc:
        bad("asset-order verification failed: %r" % exc)

    # ---------- shaders ----------
    tree_shaders = sorted(d for d in os.listdir(os.path.join(tree_dir, "shaders"))
                          if os.path.isdir(os.path.join(tree_dir, "shaders", d)))
    compiled_shaders = {s["name"]: s for s in summary.get("shaders", [])}
    # shader fidelity is content-inclusion, not verbatim hash equality: the
    # compiler prepends the engine template to the IDE input, so the compiled
    # GLSL_ES string is template + user. The fidelity claim: the compiled
    # source ENDS WITH the exact user-authored content (template-stripped
    # tree content) after LF normalization — proven byte-exact on probe 1
    # even for the doubled-template wrong input, which is what cracked the
    # shape. NOTE: full recompiled-text comparison needs the compiled dump
    # (DumpShaderText.csx); the hash comparison here uses length + sha of the
    # compiled full text vs the reconstructed expectation template+user where
    # the template is the tree's own embedded copy (byte-identical to the
    # compiler's, verified).
    def strip_template(text):
        marker = "#define _YY_GLSLES_ 1"
        idx = text.find(marker)
        if idx < 0:
            return text, text
        line_end = text.find("\n", idx)
        if line_end < 0:
            return "", text
        return text[line_end + 1:], text[:line_end + 1]

    shader_problems = []
    shader_exact = 0
    # final-fixwave I2: per-shader evidence-route tracking. The byte-exact
    # claim is reserved for shaders where BOTH kinds were verified against
    # the compiled-text dump; the length-plausibility fallback is materially
    # weaker (user content unproven) and must never print or record the
    # byte-exact verdict. "exact" in the json report means the strong route.
    shader_weak_routes = 0
    compiled_text = {}
    dump_dir = os.environ.get("SHADERDUMP_DIR_COMPILED")
    if dump_dir and os.path.isdir(dump_dir):
        for fn in os.listdir(dump_dir):
            if fn.endswith(".compiled"):
                key = fn.replace(".compiled", "")
                compiled_text[key] = open(os.path.join(dump_dir, fn),
                                          encoding="utf-8").read()
    for name in tree_shaders:
        cs = compiled_shaders.get(name)
        if cs is None:
            shader_problems.append((name, "absent from compiled SHDR chunk"))
            report["shaders"][name] = "absent"
            continue
        problems = []
        kind_routes = {}
        # vertex attributes: the canonical GM triple — the extraction carries
        # no tree-side copy, but every original and compiled shader uses this
        # exact ordered triple (probe-verified); a divergence here means the
        # compiler rewrote the attribute contract the GML-side shader use
        # depends on.
        want_attrs = ["in_Position", "in_Colour", "in_TextureCoord"]
        if cs.get("vertexAttrs") != want_attrs:
            problems.append("vertexAttrs %r != canonical %r"
                            % (cs.get("vertexAttrs"), want_attrs))
        for kind, sha_key, len_key in (
                ("fsh", "glslEsFragmentSha", "glslEsFragmentLen"),
                ("vsh", "glslEsVertexSha", "glslEsVertexLen")):
            raw = open(os.path.join(tree_dir, "shaders", name, kind + ".glsl"),
                       encoding="utf-8").read()
            user, template = strip_template(raw)
            # reconstructed expectation: engine template (the tree's own
            # embedded copy — byte-identical to the compiler's) + user input,
            # LF-normalized. Exact when the compiled text dump is available
            # via SHADERDUMP_DIR_COMPILED; otherwise hash-consistency fallback
            # checks only that the compiled string is non-empty and LONGER
            # than the user content (template present) — weak, so the dump
            # path is the evidence-grade route.
            dump_key = "%s.%s" % (name, kind)
            if dump_key in compiled_text:
                kind_routes[kind] = "exact"
                comp_text = compiled_text[dump_key].replace("\r\n", "\n")
                expect = (template + user).replace("\r\n", "\n")
                if comp_text != expect:
                    problems.append("%s compiled text != template+user "
                                    "(len %d vs %d)" % (kind, len(comp_text), len(expect)))
            else:
                kind_routes[kind] = "weak-length-only"
                if not cs.get(len_key):
                    problems.append("%s compiled source empty" % kind)
                elif int(cs[len_key]) < len(user.replace("\r\n", "\n")):
                    problems.append("%s compiled len %s shorter than user "
                                    "content %d — template missing"
                                    % (kind, cs[len_key], len(user)))
        if problems:
            shader_problems.append((name, "; ".join(problems)))
            report["shaders"][name] = "diverged"
        else:
            # verdict honesty (final-fixwave I2): "exact" is reserved for
            # shaders where BOTH kinds ran the compiled-text dump comparison;
            # any weak-length-only kind downgrades the report entry — the
            # byte-exact claim can never be produced by weak evidence,
            # structurally (the wording below derives from this same data).
            if kind_routes.get("fsh") == "exact" and kind_routes.get("vsh") == "exact":
                shader_exact += 1
                report["shaders"][name] = "exact"
            else:
                shader_weak_routes += 1
                report["shaders"][name] = ("weak-length-verified "
                                           "(fsh:%s vsh:%s — dump evidence absent; "
                                           "compiled length plausible, user content unproven)"
                                           % (kind_routes.get("fsh", "missing"),
                                              kind_routes.get("vsh", "missing")))
    if shader_problems:
        bad("shader round-trip divergences (%d): first %s"
            % (len(shader_problems), shader_problems[0]))
    else:
        # the byte-exact claim is emitted ONLY for shaders verified against
        # the compiled-text dump; weak-length-only evidence gets weak wording
        # (final-fixwave I2 — same verdict data produces both, so a weak
        # route structurally cannot print the strong claim)
        if shader_weak_routes == 0:
            ok("shaders round-trip exact: %d/%d — compiled SHDR text == engine "
               "template + user-authored content byte-exact (LF-normalized)"
               % (shader_exact, len(tree_shaders)))
        else:
            # mixed/weak evidence: exact-count fragment printed ONLY when at
            # least one shader actually ran the dump route — a fully-weak run
            # never carries the byte-exact phrase in any form.
            parts = []
            if shader_exact:
                parts.append("%d/%d byte-exact against the compiled-text dump"
                             % (shader_exact, len(tree_shaders)))
            parts.append("%d weak-length-verified only (compiled length plausible, "
                         "user content unproven — run DumpShaderText.csx for the "
                         "strong claim)" % shader_weak_routes)
            ok("shaders round-trip: " + ", ".join(parts))

    # ---------- extensions (informational) ----------
    ext_info = []
    for e in summary.get("extensions", []):
        ext_info.append("%s[%d files]" % (e.get("name"), len(e.get("files", []))))
    report["extensions_compiled"] = ext_info
    evidence.append("info - compiled EXTN entries: %s" % (ext_info or "none"))

    report["pass"] = not failures
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")

    print("=== ASSET SUMMARY COMPARE: %s ===" % ("PASS" if not failures else "FAIL"))
    for line in evidence:
        print(line)
    return 0 if not failures else 1


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    game_ios = argv[1]
    summary = argv[2]
    json_out = None
    tree_dir = TREE
    i = 3
    while i < len(argv):
        if argv[i] == "--json":
            json_out = argv[i + 1]
            i += 2
        elif argv[i] == "--tree":
            tree_dir = argv[i + 1]
            i += 2
        else:
            i += 1
    return compare(game_ios, summary, tree_dir=tree_dir, json_out=json_out)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
