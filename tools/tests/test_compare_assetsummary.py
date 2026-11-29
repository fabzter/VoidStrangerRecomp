#!/usr/bin/env python3
"""final-fixwave I2 — compare_assetsummary shader-verdict honesty tests.

Pins the verification-honesty contract of tools/verify/compare_assetsummary.py:
the byte-exact shader PASS claim is reserved for shaders whose compiled text
was verified against the DumpShaderText.csx dump (SHADERDUMP_DIR_COMPILED);
the weak fallback (compiled length >= user content length — template probably
present, content unproven) must never produce the byte-exact claim, and the
json report must record per-shader which route produced the verdict.

  (w1) weak route (no dump dir): PASS text does NOT claim byte-exact, DOES
       say weak-length-verified; report entry is not the byte-exact marker;
  (w2) exact route (correct dump content): PASS text claims byte-exact and
       the report records the exact route;
  (w3) wrong dump content still FAILs (the strong route is not a rubber stamp);
  (w4) mixed evidence (fsh dumped, vsh weak): the shader is NOT reported as
       byte-exact — partial evidence never upgrades to the strong claim;
  (w5) a shader present in the tree but absent from the compiled summary
       still FAILs regardless of route plumbing.

Plain-python asserts run as a script (repo test conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_compare_assetsummary.py
"""

import contextlib
import io
import json
import os
import struct
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "verify"))

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_compare_assetsummary:")

TEMPLATE_LINE = "#define _YY_GLSLES_ 1"
USER_FSH = "// user fragment content\nvoid main() { gl_FragColor = vec4(1.0); }\n"
USER_VSH = "// user vertex content\nvoid main() { gl_Position = vec4(0.0); }\n"


def make_game_ios(path):
    """Minimal IFF FORM with nonzero FONT/SHDR chunks."""
    font = b"\x00" * 32
    shdr = b"\x00" * 32
    body = b"FONT" + struct.pack("<I", len(font)) + font
    body += b"SHDR" + struct.pack("<I", len(shdr)) + shdr
    blob = b"FORM" + struct.pack("<I", len(body)) + body
    with open(path, "wb") as f:
        f.write(blob)
    return path


def make_tree(root):
    """One-shader, zero-font tree fixture."""
    os.makedirs(os.path.join(root, "fonts"), exist_ok=True)
    shader_dir = os.path.join(root, "shaders", "sh_test")
    os.makedirs(shader_dir)
    fsh_raw = "#version 100\n" + TEMPLATE_LINE + "\n// engine template tail\n" + USER_FSH
    vsh_raw = "#version 100\n" + TEMPLATE_LINE + "\n// engine template tail\n" + USER_VSH
    for kind, raw in (("fsh", fsh_raw), ("vsh", vsh_raw)):
        with open(os.path.join(shader_dir, kind + ".glsl"), "w", encoding="utf-8") as f:
            f.write(raw)
    with open(os.path.join(root, "project.json"), "w", encoding="utf-8") as f:
        json.dump({"assetOrders": {"fonts": [], "shaders": [{"name": "sh_test", "index": 0}]}}, f)
    with open(os.path.join(root, "fontkerning.json"), "w", encoding="utf-8") as f:
        json.dump({"fonts": {"fnt_placeholder": {"pairs": [{"first": 65, "second": 66, "amount": -1}]}}}, f)
        # non-empty truth — load_font_kerning returns {} (falsy) only for a
        # pairs-less doc; the comparator hard-fails when the truth is missing
    return {"fsh_raw": fsh_raw, "vsh_raw": vsh_raw}


def make_summary(path, include_shader=True):
    shader = {
        "name": "sh_test",
        "vertexAttrs": ["in_Position", "in_Colour", "in_TextureCoord"],
        # weak route needs compiled len >= user content len: the compiled
        # text is template + user, strictly longer than user alone
        "glslEsFragmentLen": len(USER_FSH) + 64,
        "glslEsVertexLen": len(USER_VSH) + 64,
    }
    summary = {"fonts": [], "shaders": [shader] if include_shader else [], "extensions": []}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(summary, f)
    return path


def run_compare(game_ios, summary, tree_dir, dump_dir=None):
    """Invoke compare() with the env var controlled; capture stdout.
    Returns (rc, stdout_text, report_dict)."""
    import compare_assetsummary
    report_path = os.path.join(tempfile.mkdtemp(prefix="assetcmp-report-"), "report.json")
    old_env = os.environ.pop("SHADERDUMP_DIR_COMPILED", None)
    if dump_dir is not None:
        os.environ["SHADERDUMP_DIR_COMPILED"] = dump_dir
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc = compare_assetsummary.compare(game_ios, summary, tree_dir=tree_dir,
                                              json_out=report_path)
    finally:
        os.environ.pop("SHADERDUMP_DIR_COMPILED", None)
        if old_env is not None:
            os.environ["SHADERDUMP_DIR_COMPILED"] = old_env
    report = json.load(open(report_path)) if os.path.isfile(report_path) else {}
    return rc, buf.getvalue(), report


def main():
    tmp = tempfile.mkdtemp(prefix="assetcmp-test-")
    tree = make_tree(os.path.join(tmp, "tree"))
    tree_dir = os.path.join(tmp, "tree")
    game_ios = make_game_ios(os.path.join(tmp, "game.ios"))
    summary = make_summary(os.path.join(tmp, "summary.json"))

    # --- w1: weak route — no dump dir ---
    rc, out, report = run_compare(game_ios, summary, tree_dir, dump_dir=None)
    check(rc == 0, "(w1a) weak route still passes the gate (length plausibility) rc=%d" % rc)
    check("byte-exact" not in out,
          "(w1b) weak route NEVER prints the byte-exact claim")
    check("weak" in out.lower(),
          "(w1c) weak route says weak-verified wording")
    check(report.get("shaders", {}).get("sh_test") not in ("exact", None),
          "(w1d) weak-route report entry is not the byte-exact marker (got %r)"
          % report.get("shaders", {}).get("sh_test"))

    # --- w2: exact route — correct dump content ---
    dump_dir = os.path.join(tmp, "dump-exact")
    os.makedirs(dump_dir)
    with open(os.path.join(dump_dir, "sh_test.fsh.compiled"), "w", encoding="utf-8") as f:
        f.write(tree["fsh_raw"])
    with open(os.path.join(dump_dir, "sh_test.vsh.compiled"), "w", encoding="utf-8") as f:
        f.write(tree["vsh_raw"])
    rc, out, report = run_compare(game_ios, summary, tree_dir, dump_dir=dump_dir)
    check(rc == 0, "(w2a) exact route passes rc=%d" % rc)
    check("byte-exact" in out,
          "(w2b) exact route prints the byte-exact claim")
    check(report.get("shaders", {}).get("sh_test") == "exact",
          "(w2c) exact-route report entry records the exact route (got %r)"
          % report.get("shaders", {}).get("sh_test"))

    # --- w3: wrong dump content still fails ---
    dump_bad = os.path.join(tmp, "dump-bad")
    os.makedirs(dump_bad)
    with open(os.path.join(dump_bad, "sh_test.fsh.compiled"), "w", encoding="utf-8") as f:
        f.write("totally wrong content\n")
    with open(os.path.join(dump_bad, "sh_test.vsh.compiled"), "w", encoding="utf-8") as f:
        f.write(tree["vsh_raw"])
    rc, out, report = run_compare(game_ios, summary, tree_dir, dump_dir=dump_bad)
    check(rc == 1, "(w3) wrong dump content FAILs rc=%d (strong route is not a rubber stamp)" % rc)

    # --- w4: mixed evidence — fsh dumped, vsh weak ---
    dump_mixed = os.path.join(tmp, "dump-mixed")
    os.makedirs(dump_mixed)
    with open(os.path.join(dump_mixed, "sh_test.fsh.compiled"), "w", encoding="utf-8") as f:
        f.write(tree["fsh_raw"])
    rc, out, report = run_compare(game_ios, summary, tree_dir, dump_dir=dump_mixed)
    check(rc == 0, "(w4a) mixed-evidence shader passes rc=%d" % rc)
    check(report.get("shaders", {}).get("sh_test") != "exact",
          "(w4b) mixed evidence never upgrades to the byte-exact report marker (got %r)"
          % report.get("shaders", {}).get("sh_test"))
    check("weak" in out.lower(),
          "(w4c) mixed evidence PASS text discloses the weak route")

    # --- w5: shader absent from compiled summary fails either way ---
    summary_missing = make_summary(os.path.join(tmp, "summary-missing.json"), include_shader=False)
    rc, out, report = run_compare(game_ios, summary_missing, tree_dir, dump_dir=dump_dir)
    check(rc == 1, "(w5) tree shader absent from compiled SHDR chunk FAILs rc=%d" % rc)

    print()
    if failures:
        print("FAILED: %d check(s)" % len(failures))
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
