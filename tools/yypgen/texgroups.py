#!/usr/bin/env python3
"""yypgen texture group restoration — follow-up F1.

Consumes:
  tree/project.json textureGroups      verbatim donor TGIN truth (membership
                                       per group: sprites/fonts/tilesets —
                                       extracted from the original data.win by
                                       ExportStructure.csx, carried verbatim
                                       through treebuilder build_project_json)
  tree/sprites/<name>/meta.json        per-sprite textureGroup (same truth,
                                       per-asset — authoritative for sprites)
  <outdir>/sprites|fonts|tilesets/     the generated project's .yy resources
                                       (scaffold sprites copied by generate,
                                       backing sprites + tilesets synthesized
                                       by tiles.py, fonts by fonts.py — all
                                       hardwired to texturegroups/Default)

Produces:
  <outdir>/void_stranger.yyp           TextureGroups array rewritten to the
                                       11 authored donor groups + an empty
                                       'Default' (kept: it is the IDE's
                                       mandatory default group and empty
                                       groups compile out of the TGIN — see
                                       the verification notes below)
  every sprite/font/tileset .yy        textureGroupId rewritten to the
                                       asset's donor group
  report keys + loud unmapped entries.

Group semantics (evidence-driven):

1. The original data.win TGIN carries 12 groups — the 11 authored ones plus
   __YY__0fallbacktexture.png_YYG_AUTO_GEN_TEX_GROUP_NAME_ holding texture
   page 0 and zero members. That fallback is COMPILER-SYNTHESIZED, not
   authored: the baseline 2024.14 compile (zero authored groups) already
   carries exactly one such group (lowercase-variant name) + 'default'
   holding everything. The .yyp therefore declares ONLY the 11 authored
   groups (+Default) — authoring the fallback would double it.
2. 'Default' is kept in the .yyp TextureGroups but left EMPTY (nothing
   references it after the sweep): the original project's TGIN has no
   'default'-named group, so the original IDE project either carried it
   empty (the IDE forbids deleting it) or the compiler drops empty groups —
   either way an empty Default is the faithful authored input. The
   compile-probe comparator is the verdict on what the compiler does with it.
3. Tilesets: in the original (GMS2-compiled) data.win the BGND entries ARE
   the tilesets and the TGIN assigns them directly (tree truth
   textureGroups[].tilesets). The backing sprite is compile-time-only
   (spriteNoExport: true — never a SPRT entry), so the tileset .yy's own
   textureGroupId is the operative reference; the backing sprite's is set to
   the same group for consistency.
4. Fonts: donor TGIN assigns fnt_times to Test and the other 13 to Menus —
   texture-font injection keeps the authored atlas, so the font texture must
   land in its authored group's page exactly like the original.
5. A sprite/font/tileset whose group cannot be determined is NEVER silently
   defaulted: it lands in report['unmapped'] (kind 'texgroup') and the
   pipeline fails fast (M1 discipline).

Verification: tools/verify/compare_texgroups.py + ExportTextureGroups.csx —
same-reader TGIN comparison of compiled game.ios vs original data.win.
"""

import json
import os
import re

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")

FALLBACK_NAME = "__YY__0fallbacktexture.png_YYG_AUTO_GEN_TEX_GROUP_NAME_"


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


# ----------------------------------------------------------------------
# truth
# ----------------------------------------------------------------------

def load_group_truth(tree_dir):
    """tree/project.json textureGroups -> {group: {sprites, fonts, tilesets}}
    of AUTHORED groups only (sorted membership lists). The compiler-
    synthesized fallback group is excluded — it is not authored content."""
    pj = json.load(open(os.path.join(tree_dir, "project.json"), encoding="utf-8"))
    out = {}
    for g in pj.get("textureGroups") or []:
        name = g.get("name")
        if not name or name == FALLBACK_NAME:
            continue
        out[name] = {
            "sprites": sorted(x for x in (g.get("sprites") or []) if x),
            "fonts": sorted(x for x in (g.get("fonts") or []) if x),
            "tilesets": sorted(x for x in (g.get("tilesets") or []) if x),
        }
    return out


def _memberships(truth):
    """truth -> three asset->group maps."""
    sprites, fonts, tilesets = {}, {}, {}
    for gname, g in truth.items():
        for s in g["sprites"]:
            sprites[s] = gname
        for f in g["fonts"]:
            fonts[f] = gname
        for t in g["tilesets"]:
            tilesets[t] = gname
    return sprites, fonts, tilesets


# ----------------------------------------------------------------------
# .yyp TextureGroups declaration
# ----------------------------------------------------------------------

def _group_entry(name):
    """One GMTextureGroup entry in the scaffold's compile-proven modern key
    shape (void_stranger.yyp Default entry verbatim, name substituted)."""
    return {
        "$GMTextureGroup": "",
        "%Name": name,
        "autocrop": True,
        "border": 2,
        "compressFormat": "bz2",
        "customOptions": "",
        "directory": "",
        "groupParent": None,
        "isScaled": True,
        "loadType": "default",
        "mipsToGenerate": 0,
        "name": name,
        "resourceType": "GMTextureGroup",
        "resourceVersion": "2.0",
        "targets": -1,
    }


def rewrite_yyp_groups(yyp_path, truth):
    """Replace the .yyp TextureGroups array: empty 'Default' first (IDE
    habit) then the authored groups in sorted order. Returns the count."""
    yyp = parse_lenient(yyp_path)
    names = ["Default"] + sorted(truth)
    yyp["TextureGroups"] = [_group_entry(n) for n in names]
    _write_json(yyp_path, yyp)
    return len(names)


# ----------------------------------------------------------------------
# per-resource assignment
# ----------------------------------------------------------------------

def _set_group(yy_path, group):
    yy = parse_lenient(yy_path)
    yy["textureGroupId"] = {"name": group, "path": "texturegroups/" + group}
    _write_json(yy_path, yy)


def _unmapped(report, kind, file, why):
    report.setdefault("unmapped", []).append({"kind": kind, "file": file, "why": why})


def assign_sprite(yy_path, meta, truth, report):
    """Assign one sprite .yy its textureGroupId from the tree meta. Returns
    (assigned, problems): assigned True when the .yy was written; problems
    non-empty when the group was undeterminable (loud — caller must treat as
    unmapped, never default)."""
    name = meta.get("name")
    group = meta.get("textureGroup")
    if not group:
        problems = ["sprite %s meta has no textureGroup" % name]
        return False, problems
    if group not in truth:
        problems = ["sprite %s meta textureGroup %r is not an authored group" % (name, group)]
        return False, problems
    donor = None
    for gname, g in truth.items():
        if name in g["sprites"]:
            donor = gname
            break
    if donor is not None and donor != group:
        problems = ["sprite %s meta group %r contradicts donor membership %r"
                    % (name, group, donor)]
        return False, problems
    _set_group(yy_path, group)
    return True, []


def inject(project_dir, report, tree_dir=None):
    """Rewrite texture groups across the generated project. Mutates
    project_dir in place; appends stats + loud unmapped entries into
    report."""
    tree_dir = tree_dir or TREE
    truth = load_group_truth(tree_dir)
    if len(truth) != 11:
        _unmapped(report, "texgroup", "tree/project.json",
                  "authored group truth count %d != 11 — refusing partial restoration"
                  % len(truth))
        return
    _sprites_donor, fonts_donor, tilesets_donor = _memberships(truth)

    yyp_path = os.path.join(project_dir, "void_stranger.yyp")
    report["texgroups_declared"] = rewrite_yyp_groups(yyp_path, truth)

    # ---- sprites: scaffold sprites by tree meta; backing sprites by donor
    # tileset membership ----
    spr_root = os.path.join(project_dir, "sprites")
    tree_spr_root = os.path.join(tree_dir, "sprites")
    sprites_assigned = 0
    backing_assigned = 0
    for name in sorted(os.listdir(spr_root)):
        yy_path = os.path.join(spr_root, name, name + ".yy")
        if not os.path.isfile(yy_path):
            continue
        backing_of = name[len("spr_"):] if name.startswith("spr_tile_") else None
        if backing_of and backing_of in tilesets_donor:
            _set_group(yy_path, tilesets_donor[backing_of])
            backing_assigned += 1
            continue
        meta_path = os.path.join(tree_spr_root, name, "meta.json")
        if not os.path.isfile(meta_path):
            _unmapped(report, "texgroup", name,
                      "no tree sprite meta — group undeterminable")
            continue
        meta = json.load(open(meta_path, encoding="utf-8"))
        assigned, problems = assign_sprite(yy_path, meta, truth, report)
        if assigned:
            sprites_assigned += 1
        else:
            for p in problems:
                _unmapped(report, "texgroup", name, p)
    report["texgroup_sprites_assigned"] = sprites_assigned
    report["texgroup_backing_sprites_assigned"] = backing_assigned

    # ---- fonts ----
    fonts_root = os.path.join(project_dir, "fonts")
    fonts_assigned = 0
    if os.path.isdir(fonts_root):
        for name in sorted(os.listdir(fonts_root)):
            yy_path = os.path.join(fonts_root, name, name + ".yy")
            if not os.path.isfile(yy_path):
                continue
            group = fonts_donor.get(name)
            if not group:
                _unmapped(report, "texgroup", name,
                          "font absent from donor TGIN membership — group undeterminable")
                continue
            _set_group(yy_path, group)
            fonts_assigned += 1
    report["texgroup_fonts_assigned"] = fonts_assigned

    # ---- tilesets ----
    ts_root = os.path.join(project_dir, "tilesets")
    tilesets_assigned = 0
    if os.path.isdir(ts_root):
        for name in sorted(os.listdir(ts_root)):
            yy_path = os.path.join(ts_root, name, name + ".yy")
            if not os.path.isfile(yy_path):
                continue
            group = tilesets_donor.get(name)
            if not group:
                _unmapped(report, "texgroup", name,
                          "tileset absent from donor TGIN membership — group undeterminable")
                continue
            _set_group(yy_path, group)
            tilesets_assigned += 1
    report["texgroup_tilesets_assigned"] = tilesets_assigned

    # ---- residue audit: anything still pointing at texturegroups/Default is
    # an unassigned asset — loud, never silent ----
    residue = []
    for sub in ("sprites", "fonts", "tilesets"):
        root = os.path.join(project_dir, sub)
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                if not f.endswith(".yy"):
                    continue
                p = os.path.join(dirpath, f)
                if '"texturegroups/Default"' in open(p, encoding="utf-8").read():
                    residue.append(os.path.relpath(p, project_dir))
    report["texgroup_default_residue"] = len(residue)
    for r in residue[:20]:
        _unmapped(report, "texgroup", r,
                  "still references texturegroups/Default after the sweep — unassigned asset")
