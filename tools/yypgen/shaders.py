#!/usr/bin/env python3
"""yypgen shader injection — task 6.

Consumes:
  tree/shaders/<name>/fsh.glsl + vsh.glsl   extraction GLSL ES sources
                                          (byte-identical to the decompiled
                                          GLSL_ES_Fragment/GLSL_ES_Vertex
                                          variants — verified 2026-11-28)

EXTRACTION SHAPE FACT (compile-probe-cracked 2026-11-28): the compiled
GLSL_ES strings — and therefore the extraction — are the RUNTIME shape:
engine template + `#define _YY_GLSLES_ 1` + user-authored content. The
engine template is byte-identical across all 7 shaders x 2 stages (one hash
each) and byte-identical to what the 2024.14 compiler itself prepends
verbatim to its input (verified: compiled-out == template + input exactly).
The IDE source file therefore carries ONLY the user-authored content —
feeding the whole extraction verbatim produces a doubled template in the
compiled output (proven on probe 1). The injection strips everything up to
and including the first `#define _YY_GLSLES_ 1` line; the remainder is the
IDE input, verified byte-exact by the round-trip comparator against the
compiled SHDR chunk's user tail.

Produces:
  <outdir>/shaders/<name>/<name>.yy         GMShader rv2.0 modern shape
  <outdir>/shaders/<name>/<name>.fsh|.vsh   byte-verbatim copies, renamed to
                                            the IDE's <name>.fsh/.vsh contract
  registrations in void_stranger.yyp resources + resource_order + the
  Shaders GMFolder.

.yy shape evidence (controller-verified, gh api code search 2026-11-28):
  modern (Pixel-Composer, IDE 2024 era):   $GMShader/%Name/rv2.0/type 1,
                                           minimal key set;
  legacy (deltarune-chapt5-decomp):        rv1.0 without %Name — same minimal
                                           key set otherwise.
  GMShader is one of the resource types that never grew a large schema:
  `type` is the shader language (1 = GLSL ES, confirmed against the
  extraction's `Type: GLSL_ES` details) and the sources are implicit
  sibling files <name>.fsh/<name>.vsh — there is no source-path key.
  Chosen: the modern rv2.0 shape (the 2024.14 project reader is %Name-strict
  for embedded entries; asset .yy files get the same treatment defensively —
  the shape is a strict superset and compile-proven in real projects).

GLSL ES is the correct source language for a macOS VM build: the compiler
translates GLSL ES per-target (HLSL/Metal) — exactly what the original
Windows compile consumed.
"""

import json
import os
import re
import shutil

import regutil

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def tree_shader_names(tree_dir):
    sd = os.path.join(tree_dir, "shaders")
    return sorted(d for d in os.listdir(sd)
                  if os.path.isdir(os.path.join(sd, d)))


GLSLES_MARKER = "#define _YY_GLSLES_ 1"


def strip_engine_template(text):
    """the IDE-input shape: user-authored content only. The compiled/extracted
    GLSL_ES source is template + marker + user; the compiler prepends the
    template itself, so everything up to and including the first marker line
    is dropped. LF/CRLF tolerant. Returns (user_text, stripped_chars)."""
    idx = text.find(GLSLES_MARKER)
    if idx < 0:
        return text, 0
    line_end = text.find("\n", idx)
    if line_end < 0:
        return "", len(text)
    return text[line_end + 1:], line_end + 1


def build_shader_yy(name):
    """GMShader .yy in the modern rv2.0 shape — key order mirrored from the
    Pixel-Composer real-project reference (IDE 2024 era)."""
    return {
        "$GMShader": "",
        "%Name": name,
        "name": name,
        "parent": {"name": "Shaders", "path": "folders/Shaders.yy"},
        "resourceType": "GMShader",
        "resourceVersion": "2.0",
        "type": 1,
    }


def asset_order(tree_dir, section, names):
    """Sort `names` by the original asset-order index (tree/project.json),
    falling back to input order for anything unlisted. Compile order of
    shader assets is semantically irrelevant (asset references are symbolic)
    but deterministic ordering keeps resource_order stable across runs and
    preserves the original relative order for free."""
    pj_path = os.path.join(tree_dir, "project.json")
    try:
        pj = json.load(open(pj_path, encoding="utf-8"))
        order = {e["name"]: e["index"] for e in pj["assetOrders"][section]}
    except Exception:
        order = {}
    return sorted(names, key=lambda n: (order.get(n, 1 << 30), n))


def inject(project_dir, report, tree_dir=None):
    """Inject all tree shaders. Mutates project_dir in place; appends stats +
    loud unmapped entries into report."""
    tree_dir = tree_dir or TREE
    ts_dir = os.path.join(tree_dir, "shaders")
    names = asset_order(tree_dir, "shaders", tree_shader_names(tree_dir))

    created = 0
    entries = []
    for name in names:
        src_fsh = os.path.join(ts_dir, name, "fsh.glsl")
        src_vsh = os.path.join(ts_dir, name, "vsh.glsl")
        if not (os.path.isfile(src_fsh) and os.path.isfile(src_vsh)):
            report["unmapped"].append(
                {"kind": "shader", "file": name,
                 "why": "extraction fsh.glsl/vsh.glsl missing"})
            continue
        d = os.path.join(project_dir, "shaders", name)
        if os.path.exists(d):
            shutil.rmtree(d)
        os.makedirs(d)
        for src, out_name in ((src_fsh, name + ".fsh"), (src_vsh, name + ".vsh")):
            raw = open(src, encoding="utf-8").read()
            user, stripped = strip_engine_template(raw)
            if stripped == 0:
                report["unmapped"].append(
                    {"kind": "shader", "file": "%s/%s" % (name, out_name),
                     "why": "no _YY_GLSLES_ template marker found — injection "
                            "shape assumption broken, source kept verbatim"})
            if not user.strip():
                report["unmapped"].append(
                    {"kind": "shader", "file": "%s/%s" % (name, out_name),
                     "why": "template strip produced empty user content"})
            with open(os.path.join(d, out_name), "w", encoding="utf-8") as f:
                f.write(user)
        _write_json(os.path.join(d, name + ".yy"), build_shader_yy(name))
        entries.append((name, "shaders/%s/%s.yy" % (name, name)))
        created += 1
    report["shaders_injected"] = created

    yyp_path = os.path.join(project_dir, "void_stranger.yyp")
    ro_path = os.path.join(project_dir, "void_stranger.resource_order")
    regutil.register_folder(yyp_path, ro_path, project_dir, "Shaders", report)
    if entries and regutil.insert_yyp_resources(yyp_path, entries, report) and \
            regutil.append_resource_order(ro_path, entries, report):
        report["shaders_registered"] = len(entries)
