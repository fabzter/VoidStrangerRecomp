#!/usr/bin/env python3
"""compare_texgroups.py — THE texture-group semantic verification (F1).

Compares the TGIN chunk of the 2024.14-compiled game.ios against the original
data.win — both decoded by the SAME UndertaleModLib reader
(ExportTextureGroups.csx, or a historical ExportStructure.csx
texture_groups.json dump for the donor), so serialization-generation
differences are abstracted away and what remains is pure semantic content.

PASS criteria (the F1 brief's verification standard):
  1. the compiled group name MULTISET equals the original's exactly — no
     missing authored group, no spurious extra group (a stray empty
     'Default' would be a spurious group and FAILS);
  2. per-group asset membership exact for sprites AND fonts AND tilesets —
     every asset lands in the same group the original carries it in.

Texture page COUNTS are informational evidence, never pass criteria: the
2024.14 texture packer re-lays-out pages, so page counts per group diverge
legitimately while group MEMBERSHIP stays exact. Group chunk ORDER is
informational too — nothing in the decompiled GML references texture groups
numerically (only texture_prefetch/flush by NAME).

Usage:
  python3 tools/verify/compare_texgroups.py original_dump.json compiled_dump.json
          [--json REPORT]
original_dump may be either an ExportTextureGroups.csx object dump
({"groups": [...]}) or the historical ExportStructure.csx bare-array dump.
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
"""

import argparse
import json
import sys

KINDS = ("sprites", "fonts", "tilesets")


FALLBACK_PATTERN = "__yy__0fallbacktexture.png_yyg_auto_gen_tex_group_name_"


def canon_name(name):
    """Canonical group name — case-folded for cross-generation comparison.
    PROVEN compile-probe fact (F1, 2026-11-29, out/igor-texgrp): the 2024.14
    asset compiler serializes EVERY TGIN group name LOWERCASE — authored
    'Cutscenes' compiles to 'cutscenes', the synthesized fallback is equally
    lowercased ('__yy__0fallbacktexture...' vs the donor's uppercase variant).
    The donor-era compiler serialized the authored casing verbatim. Exact-case
    comparison is therefore impossible-by-construction across generations —
    the case-folded comparison is the strongest achievable group-name fidelity
    claim, and the boot-log texture_prefetch evidence is the behavioral proof
    that the runner's group lookups resolve regardless of the serialization
    casing. Membership (which assets land in which group) is unaffected by
    this normalization."""
    return name.lower() if name else name


def load_dump(path):
    """Normalize either dump shape into {group_name: {kind: [names]},
    order: [names], raw: doc}."""
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    if isinstance(doc, list):
        groups = doc
        order = [canon_name(g.get("name")) for g in groups]
    elif isinstance(doc, dict) and "groups" in doc:
        groups = doc["groups"]
        order = [canon_name(g.get("name")) for g in sorted(groups, key=lambda g: g.get("index", 0))]
    else:
        raise ValueError("unrecognized dump shape in %s" % path)
    out = {}
    for g in groups:
        name = canon_name(g.get("name"))
        entry = {k: sorted(x for x in (g.get(k) or []) if x) for k in KINDS}
        entry["texturePages"] = len(g.get("texturePages") or [])
        if name in out:
            raise ValueError("duplicate group %r in %s" % (name, path))
        out[name] = entry
    return {"groups": out, "order": order, "raw": doc}


def compare(original_path, compiled_path, json_out=None):
    failures = []
    evidence = []
    report = {"original": original_path, "compiled": compiled_path,
              "groups": {}, "verdict": None}

    def ok(msg):
        evidence.append("ok   - " + msg)

    def bad(msg):
        failures.append(msg)
        evidence.append("FAIL - " + msg)

    def info(msg):
        evidence.append("info - " + msg)

    og = load_dump(original_path)
    cg = load_dump(compiled_path)
    o_names = og["groups"]
    c_names = cg["groups"]

    info("original groups: %d  compiled groups: %d" % (len(o_names), len(c_names)))

    # ---- 1. group name multiset equality ----
    missing = sorted(set(o_names) - set(c_names))
    spurious = sorted(set(c_names) - set(o_names))
    if missing:
        bad("groups missing in compiled: %s" % missing)
    else:
        ok("every original group present in compiled (%d)" % len(o_names))
    if spurious:
        detail = []
        for n in spurious:
            g = c_names[n]
            member_count = sum(len(g[k]) for k in KINDS)
            detail.append("%s (%d members, %d pages)"
                          % (n, member_count, g["texturePages"]))
        bad("spurious groups in compiled: %s" % detail)
    else:
        ok("no spurious groups in compiled")

    # ---- 2. per-group membership equality ----
    shared = sorted(set(o_names) & set(c_names))
    total_assets = 0
    exact_assets = 0
    for name in shared:
        o, c = o_names[name], c_names[name]
        group_status = {}
        diverged = []
        for kind in KINDS:
            om, cm = o[kind], c[kind]
            total_assets += len(om)
            group_status[kind] = {"original": len(om), "compiled": len(cm)}
            if om == cm:
                exact_assets += len(om)
                continue
            only_o = sorted(set(om) - set(cm))
            only_c = sorted(set(cm) - set(om))
            bits = []
            if only_o:
                bits.append("missing %d (first: %s)" % (len(only_o), only_o[:3]))
            if only_c:
                bits.append("misplaced-here %d (first: %s)" % (len(only_c), only_c[:3]))
            diverged.append("%s: %s" % (kind, "; ".join(bits) if bits else
                                        "order-only difference"))
        if diverged:
            bad("group %s membership diverges — %s" % (name, " | ".join(diverged)))
            group_status["status"] = "diverged"
        else:
            group_status["status"] = "exact"
        if o["texturePages"] != c["texturePages"]:
            info("group %s pages: original %d vs compiled %d (packer re-layout — informational)"
                 % (name, o["texturePages"], c["texturePages"]))
        report["groups"][name] = group_status

    if not failures:
        ok("per-group membership exact across %d groups, %d assets"
           % (len(shared), total_assets))

    # ---- informational: chunk order ----
    o_order = [n for n in og["order"] if n in c_names]
    c_order = list(cg["order"])
    if o_order == c_order:
        info("group chunk order identical")
    else:
        info("group chunk order differs (informational — no numeric group references in GML): "
             "original %s vs compiled %s" % (o_order, c_order))

    report["verdict"] = "PASS" if not failures else "FAIL"
    report["failures"] = failures
    report["assets_compared"] = total_assets

    for line in evidence:
        print(line)
    print("compare_texgroups: %s — original groups %d, compiled %d, assets compared %d"
          % (report["verdict"], len(o_names), len(c_names), total_assets))
    if json_out:
        with open(json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    return 0 if not failures else 1


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("original")
    ap.add_argument("compiled")
    ap.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv[1:])
    try:
        return compare(args.original, args.compiled, json_out=args.json_out)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print("compare_texgroups: harness error: %r" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
