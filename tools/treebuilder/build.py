#!/usr/bin/env python3
"""Tree builder — assembles the canonical source tree (tree/) from decompiled/
extraction artifacts.

Format authority: docs/tree-format.md (PINNED, Task 3).

Task 4 scope (full asset population): every section of the layout is populated —
gml byte-exact, sprites (frames + synthesized meta.json with TPAG provenance),
sounds (+ _groups.json verbatim assignment record), rooms byte-exact passthrough,
tilesets/fonts/strings/textdb byte-exact passthrough, shaders (GLSL ES sources
renamed to vsh/fsh.glsl), and the split sections (paths, backgrounds, extensions).
Copy semantics: hardlink where possible (same filesystem; the tree is large),
falling back to a byte copy on cross-device or unsupported-link errors.

Usage: python3 tools/treebuilder/build.py [--tree DIR] [--force]

The tree is gitignored (derived copyrighted content) — never commit it.
"""

import argparse
import json
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DECOMPILED = os.path.join(REPO, "decompiled")
METADATA = os.path.join(DECOMPILED, "metadata")
ORIGINAL = os.path.join(REPO, "original")
DEFAULT_TREE = os.path.join(REPO, "tree")

# Canonical sections — must match docs/tree-format.md and test_tree_layout.py.
SECTIONS = [
    "gml",
    "rooms",
    "sprites",
    "sounds",
    "tilesets",
    "fonts",
    "shaders",
    "strings",
    "textdb",
    "paths",
    "backgrounds",
    "extensions",
]

PROJECT_FORMAT_VERSION = 1

# Sprite meta.json: keys promoted to the contracted top-level / frames schema
# (docs/tree-format.md §1.3). Everything else in the extraction sprite json is
# a "remaining lossless sprite field" and lands in props VERBATIM — the props
# schema example is the canonical remainder set (frameCount is absent there
# because it is derivable as len(frames), but it stays in props anyway as a
# verbatim remaining field; consumers ignore what they don't need).
SPRITE_TLDS = {"name", "frames", "playbackSpeed", "spriteType"}

_stats = {"linked": 0, "copied": 0, "synthesized": 0}


def load_metadata(name):
    path = os.path.join(METADATA, name)
    with open(path) as f:
        return json.load(f)


def link_or_copy(src, dst):
    """Byte-identical copy via hardlink where possible, byte-copy fallback.

    Hardlink tradeoff, acknowledged per the format's copy semantics: edits in
    the tree that write-by-replacement (all normal editors, and Task 6's
    enrichment rewrite) break the hardlink and leave the extraction pristine —
    the content test then catches the divergence as designed. A true in-place
    byte mutation of a hardlinked file would propagate to the extraction copy
    and be invisible to byte comparison; that is accepted because both tree and
    decompiled/ are derived artifacts regenerable from original/, and nothing
    in the pipeline mutates files in place. Fallback covers cross-device links
    and filesystems without hardlink support.

    Donor-sourced files MUST NOT go through here — use copy_verbatim(): a
    hardlink into original/ shares an inode with the PRISTINE DONOR itself,
    and a truncate-in-place edit of the tree file then corrupts original/
    (the sha256 donor gate bricks everything). decompiled/ is regenerable;
    original/ is not.
    """
    real = os.path.realpath(src)
    if real.startswith(os.path.realpath(ORIGINAL) + os.sep):
        raise RuntimeError(f"refusing to hardlink donor-sourced file {src} — copy_verbatim() required")
    if os.path.lexists(dst):
        os.remove(dst)
    try:
        os.link(src, dst)
        _stats["linked"] += 1
    except OSError:
        shutil.copyfile(src, dst)
        _stats["copied"] += 1


def copy_verbatim(src, dst):
    """Byte-identical COPY, never a hardlink — mandatory for donor-sourced
    files (original/). See link_or_copy's donor note: the tree must never
    share an inode with original/, or in-place edits corrupt the pristine
    donor."""
    if os.path.lexists(dst):
        os.remove(dst)
    shutil.copyfile(src, dst)
    _stats["copied"] += 1


def write_json(dst, obj):
    """Synthesized tree JSON: UTF-8, LF, 2-space indent (§5)."""
    with open(dst, "w", newline="\n") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")
    _stats["synthesized"] += 1


def build_project_json():
    """Assemble project.json per docs/tree-format.md §1.4.

    assetOrders is copied verbatim from asset_indices.json — this is the
    index-stability pin: numeric asset references in GML index into these
    arrays, so their order IS correctness. general.json (gen8 config incl.
    bytecode version, roomOrder, fps) passes through verbatim as 'game'.
    """
    project = {
        "format": PROJECT_FORMAT_VERSION,
        "generatedBy": "tools/treebuilder/build.py",
        "game": load_metadata("general.json"),
        "assetOrders": load_metadata("asset_indices.json"),
        "textureGroups": load_metadata("texture_groups.json"),
        "audioGroups": load_metadata("audio_groups.json"),
        "extensions": load_metadata("extensions.json"),
    }
    return project


# ---------------------------------------------------------------------------
# Section builders
# ---------------------------------------------------------------------------

def build_gml(tree):
    """§1.1: byte-identical copies of decompiled/code/CodeEntries/*.gml."""
    src_dir = os.path.join(DECOMPILED, "code", "CodeEntries")
    dst_dir = os.path.join(tree, "gml")
    n = 0
    for entry in sorted(os.listdir(src_dir)):
        if not entry.endswith(".gml"):
            continue
        link_or_copy(os.path.join(src_dir, entry), os.path.join(dst_dir, entry))
        n += 1
    return n


def build_rooms(tree):
    """§1.5: byte-identical passthrough of decompiled/metadata/rooms/*.json —
    the extraction format is already proven lossless (tile layers incl.)."""
    src_dir = os.path.join(METADATA, "rooms")
    dst_dir = os.path.join(tree, "rooms")
    n = 0
    for room in sorted(os.listdir(src_dir)):
        if not room.endswith(".json"):
            continue
        link_or_copy(os.path.join(src_dir, room), os.path.join(dst_dir, room))
        n += 1
    return n


def sprite_group_membership():
    """sprite name -> texture group name, from texture_groups.json (verbatim)."""
    groups = load_metadata("texture_groups.json")
    membership = {}
    for g in groups:
        for sprite in g["sprites"]:
            membership[sprite] = g["name"]
    return membership


def build_sprite_meta(sd, group_name):
    """Synthesize meta.json per §1.3 from the extraction sprite json.

    frames[].source*/target* are the TPAG texture-page rectangles; top-level
    targetX/Y/W/H is the frame-0 target placement (convenience copy; per-frame
    rects are authoritative for multi-frame sprites).
    """
    frames = []
    for fr in sd["frames"]:
        tex = fr["texture"]
        idx = fr["index"]
        frames.append({
            "index": idx,
            "file": f"frame-{idx}.png",
            "sourceX": tex["sourceX"],
            "sourceY": tex["sourceY"],
            "sourceW": tex["sourceWidth"],
            "sourceH": tex["sourceHeight"],
            "targetX": tex["targetX"],
            "targetY": tex["targetY"],
            "targetW": tex["targetWidth"],
            "targetH": tex["targetHeight"],
            "texturePage": tex["texturePage"],
            "tpagIndex": tex["tpagIndex"],
            "boundingW": tex["boundingWidth"],
            "boundingH": tex["boundingHeight"],
        })
    f0 = frames[0]
    props = {k: v for k, v in sd.items() if k not in SPRITE_TLDS}
    return {
        "name": sd["name"],
        "targetX": f0["targetX"],
        "targetY": f0["targetY"],
        "targetW": f0["targetW"],
        "targetH": f0["targetH"],
        "frames": frames,
        "speed": sd["playbackSpeed"],
        "type": sd["spriteType"],
        "textureGroup": group_name,
        "props": props,
    }


def build_sprites(tree):
    """§1.3: frames (renamed <idx>.png -> frame-<idx>.png, byte-identical)
    plus synthesized meta.json with full TPAG provenance."""
    src_root = os.path.join(DECOMPILED, "sprites")
    dst_root = os.path.join(tree, "sprites")
    membership = sprite_group_membership()
    n, total_frames = 0, 0
    for name in sorted(os.listdir(src_root)):
        src_dir = os.path.join(src_root, name)
        if not os.path.isdir(src_dir):
            continue
        sd_path = os.path.join(src_dir, name + ".json")
        with open(sd_path) as f:
            sd = json.load(f)
        dst_dir = os.path.join(dst_root, name)
        os.makedirs(dst_dir, exist_ok=True)
        for fr in sd["frames"]:
            idx = fr["index"]
            link_or_copy(os.path.join(src_dir, f"{idx}.png"),
                         os.path.join(dst_dir, f"frame-{idx}.png"))
            total_frames += 1
        meta = build_sprite_meta(sd, membership.get(name))
        write_json(os.path.join(dst_dir, "meta.json"), meta)
        n += 1
    return n, total_frames


def build_sounds(tree):
    """§1.5: sound files flat in sounds/ (names unique across groups —
    verified in extraction metadata) byte-identical from decompiled/audio/;
    _groups.json maps sound name -> its verbatim sounds.json entry."""
    meta = load_metadata("sounds.json")
    dst_dir = os.path.join(tree, "sounds")
    groups = {}
    n = 0
    for entry in meta["sounds"]:
        src = os.path.join(DECOMPILED, "audio", entry["output_file"])
        ext = os.path.splitext(entry["output_file"])[1]
        link_or_copy(src, os.path.join(dst_dir, entry["name"] + ext))
        groups[entry["name"]] = entry
        n += 1
    write_json(os.path.join(dst_dir, "_groups.json"), groups)
    return n


def build_tilesets(tree):
    """§1.5: byte-identical copy pair json+png per tileset."""
    src_dir = os.path.join(DECOMPILED, "tilesets")
    dst_dir = os.path.join(tree, "tilesets")
    n = 0
    for f in sorted(os.listdir(src_dir)):
        if not (f.endswith(".json") or f.endswith(".png")):
            continue
        link_or_copy(os.path.join(src_dir, f), os.path.join(dst_dir, f))
        n += 1
    return n


def font_tpag_provenance():
    """font name -> verbatim TPAG item record, from texture_page_items.json
    owner scan (the 'where available' merge input of §1.5)."""
    items = load_metadata("texture_page_items.json")["items"]
    prov = {}
    for item in items:
        for owner in item.get("owners", []):
            if owner.get("type") == "font" and owner.get("name") not in prov:
                # strip the owners list: it is reverse-lookup bookkeeping,
                # not font provenance
                record = {k: v for k, v in item.items() if k != "owners"}
                prov[owner["name"]] = record
    return prov


def build_fonts(tree):
    """§1.5: png + glyph csv byte-identical; <name>.json synthesized from the
    fonts_summary.json entry (metrics) merged with TPAG texture provenance
    where available — plus textureGroup membership for completeness."""
    src_dir = os.path.join(DECOMPILED, "fonts")
    dst_dir = os.path.join(tree, "fonts")
    summary = json.load(open(os.path.join(src_dir, "fonts_summary.json")))
    tpag = font_tpag_provenance()
    font_group = {}
    for g in load_metadata("texture_groups.json"):
        for fname in g["fonts"]:
            font_group[fname] = g["name"]
    n = 0
    for entry in summary:
        name = entry["name"]
        link_or_copy(os.path.join(src_dir, name + ".png"),
                     os.path.join(dst_dir, name + ".png"))
        link_or_copy(os.path.join(src_dir, "glyphs_" + name + ".csv"),
                     os.path.join(dst_dir, "glyphs_" + name + ".csv"))
        fj = dict(entry)  # fonts_summary entry verbatim — the font metrics
        if name in tpag:
            fj["texture"] = tpag[name]
        fj["textureGroup"] = font_group.get(name)
        write_json(os.path.join(dst_dir, name + ".json"), fj)
        n += 1
    return n


def build_shaders(tree):
    """§1.5: GLSL ES vertex/fragment sources as vsh.glsl/fsh.glsl (the
    portable sources); HLSL binaries are donor artifacts, not tree content."""
    src_root = os.path.join(DECOMPILED, "shaders")
    dst_root = os.path.join(tree, "shaders")
    n = 0
    for name in sorted(os.listdir(src_root)):
        src_dir = os.path.join(src_root, name)
        if not os.path.isdir(src_dir):
            continue
        dst_dir = os.path.join(dst_root, name)
        os.makedirs(dst_dir, exist_ok=True)
        link_or_copy(os.path.join(src_dir, "GLSL_ES_Vertex.txt"),
                     os.path.join(dst_dir, "vsh.glsl"))
        link_or_copy(os.path.join(src_dir, "GLSL_ES_Fragment.txt"),
                     os.path.join(dst_dir, "fsh.glsl"))
        n += 1
    return n


def build_strings(tree):
    """§1.5: byte-identical copy of the string table."""
    link_or_copy(os.path.join(DECOMPILED, "strings", "strings.json"),
                 os.path.join(tree, "strings", "strings.json"))
    return 1


def build_textdb(tree):
    """§1.5: the encoded companion csv from original/ byte-identical, plus the
    decoded bilingual text database from the extraction byte-identical.

    The csv is COPY_VERBATIM, never hardlinked: it is sourced from original/
    itself, and a hardlink would share an inode with the pristine donor — a
    truncate-in-place edit in the tree would corrupt original/ and brick the
    sha256 donor gate. The csv is a WRITABLE tree surface (the rebuilder uses
    it as the companion source); writable surfaces must be safe to edit."""
    dst_dir = os.path.join(tree, "textdb")
    copy_verbatim(os.path.join(ORIGINAL, "voidstranger_data.csv"),
                  os.path.join(dst_dir, "voidstranger_data.csv"))
    link_or_copy(os.path.join(DECOMPILED, "script_grid_decoded.csv"),
                 os.path.join(dst_dir, "decoded.csv"))
    return 2


def build_paths(tree):
    """§1.5: split decompiled/metadata/paths.json — one file per path."""
    paths = load_metadata("paths.json")
    dst_dir = os.path.join(tree, "paths")
    for p in paths:
        write_json(os.path.join(dst_dir, p["name"] + ".json"), p)
    return len(paths)


def build_backgrounds(tree):
    """§1.5: split decompiled/metadata/backgrounds.json — one json per
    background; png shared with the tileset of the same name (the same asset —
    backgrounds and tilesets are one table in this game). The png is hardlinked
    from the extraction tilesets dir like every other binary asset."""
    backgrounds = load_metadata("backgrounds.json")
    ts_dir = os.path.join(DECOMPILED, "tilesets")
    dst_dir = os.path.join(tree, "backgrounds")
    for b in backgrounds:
        write_json(os.path.join(dst_dir, b["name"] + ".json"), b)
        link_or_copy(os.path.join(ts_dir, b["name"] + ".png"),
                     os.path.join(dst_dir, b["name"] + ".png"))
    return len(backgrounds)


def build_extensions(tree):
    """§1.5: the extension record(s) — one json per extension, named by the
    lowercase extension name (extensions/steamworks.json)."""
    extensions = load_metadata("extensions.json")
    dst_dir = os.path.join(tree, "extensions")
    for e in extensions:
        write_json(os.path.join(dst_dir, e["name"].lower() + ".json"), e)
    return len(extensions)

# ---------------------------------------------------------------------------
# baseline.json — as-built hashes of the NOT-CONSUMED tree surfaces.
#
# The rebuilder (vstool rebuild) consumes only gml/, rooms/, sprite meta.json,
# sounds/, and textdb/voidstranger_data.csv. Every other tree file is a
# provenance/dead-edit surface in Phase 1: editing it changes nothing in the
# output. baseline.json pins the as-built sha256 of exactly those files so the
# rebuilder can hash-diff them and REPORT edits loudly (report.unsupportedDiffs)
# instead of letting them evaporate silently. The rules here MUST mirror the
# scanning rules in vstool RebuildCommand (UnsupportedSections) — both sides
# implement the same spec, documented in docs/tree-format.md §7:
#
#   - project.json                                    whole file (content)
#   - fonts/, shaders/, tilesets/, backgrounds/,
#     paths/, extensions/, strings/                   every file, recursively
#   - textdb/decoded.csv                              decoded reference only
#     (textdb/voidstranger_data.csv IS consumed — not watched)
#   - sprites/<name>/frame-*.png                      pixel edits are invisible
#     (texture repacking is out of Phase-1 scope; meta.json IS consumed)
#
# Consumed sections (gml/, rooms/, sounds/, sprite meta.json) are NOT in the
# baseline — their diffs are real replacements handled by the asset diff.
# ---------------------------------------------------------------------------
BASELINE_WATCH_SECTIONS = ["fonts", "shaders", "tilesets", "backgrounds", "paths", "extensions", "strings"]


def iter_watched_files(tree):
    """Yield tree-relative paths (forward slashes) of every file the rebuild
    does NOT consume — the baseline.json watch set. Must mirror vstool's
    UnsupportedSections scanner exactly."""
    watched = []
    watched.append("project.json")
    for section in BASELINE_WATCH_SECTIONS:
        root = os.path.join(tree, section)
        if not os.path.isdir(root):
            continue
        for dirpath, _dirs, files in os.walk(root):
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(dirpath, f), tree)
                watched.append(rel.replace(os.sep, "/"))
    decoded = os.path.join(tree, "textdb", "decoded.csv")
    if os.path.isfile(decoded):
        watched.append("textdb/decoded.csv")
    sprites_root = os.path.join(tree, "sprites")
    if os.path.isdir(sprites_root):
        import re as _re
        frame_re = _re.compile(r"^frame-\d+\.png$")
        for name in sorted(os.listdir(sprites_root)):
            sdir = os.path.join(sprites_root, name)
            if not os.path.isdir(sdir):
                continue
            for f in sorted(os.listdir(sdir)):
                if frame_re.match(f):
                    watched.append(f"sprites/{name}/{f}")
    return sorted(set(watched))


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_baseline(tree):
    """Write tree/baseline.json: sha256 of every not-consumed tree file as
    built. Consumed by vstool rebuild to loud-report edits that cannot land
    in the output (docs/tree-format.md §7)."""
    files = {}
    for rel in iter_watched_files(tree):
        files[rel] = sha256_file(os.path.join(tree, rel.replace("/", os.sep)))
    baseline = {
        "format": 1,
        "generatedBy": "tools/treebuilder/build.py",
        "purpose": "as-built sha256 of tree files the Phase-1 rebuild does NOT consume; "
                   "vstool rebuild hash-diffs these and reports edits as unsupportedDiffs "
                   "(docs/tree-format.md §7)",
        "files": files,
    }
    write_json(os.path.join(tree, "baseline.json"), baseline)
    return len(files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=DEFAULT_TREE, help="target tree directory")
    ap.add_argument("--force", action="store_true",
                    help="overwrite an existing tree — rewrites project.json and every "
                         "section in place (files are hardlink/copy REPLACED, never merged; "
                         "nothing outside the canonical layout is touched)")
    args = ap.parse_args()

    tree = args.tree

    if not os.path.isdir(DECOMPILED):
        print(f"ERROR: decompiled/ not found at {DECOMPILED} — nothing to build from", file=sys.stderr)
        return 2

    if os.path.exists(tree) and not os.path.isdir(tree):
        print(f"ERROR: {tree} exists and is not a directory", file=sys.stderr)
        return 2

    if os.path.isdir(tree) and os.path.exists(os.path.join(tree, "project.json")) and not args.force:
        # Idempotent-by-default is fine for missing pieces, but a rewrite of
        # project.json without --force would silently mask asset-order edits.
        # Refuse loudly instead.
        print(f"ERROR: {tree}/project.json already exists — pass --force to rebuild the tree", file=sys.stderr)
        return 2

    # Section skeleton.
    os.makedirs(tree, exist_ok=True)
    for section in SECTIONS:
        os.makedirs(os.path.join(tree, section), exist_ok=True)

    # project.json — the index-stability pin.
    project = build_project_json()
    write_json(os.path.join(tree, "project.json"), project)

    counts = {k: (len(v) if isinstance(v, list) else v) for k, v in project["assetOrders"].items()}
    print(f"project.json: format v{PROJECT_FORMAT_VERSION}, asset orders pinned verbatim "
          f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})")

    n_gml = build_gml(tree)
    print(f"gml: {n_gml} entries (byte-identical hardlink/copy)")

    # gml/ has just been rewritten PRISTINE — any enrichment reverse map left
    # over now describes files that no longer exist (their pre-enrichment
    # bytes were replaced by pristine hardlinks). Keeping it deadlocks the
    # next enrich.py run: fresh substitutions are computed for files the
    # stale map already covers, and the re-anchoring guard hard-refuses with
    # a remedy message ("rebuild the tree pristine and re-enrich") that
    # describes the exact sequence that just failed. A map describing
    # nonexistent files is wrong to keep — delete it. Re-enrichment after a
    # tree refresh is the documented workflow (enrich.py rewrites the map).
    enrichment_map = os.path.join(tree, "gml", "_enrichment.json")
    if os.path.isfile(enrichment_map):
        os.remove(enrichment_map)
        print("gml/_enrichment.json removed — gml rewritten pristine; re-run "
              "tools/treebuilder/enrich.py to re-enrich")
    n_rooms = build_rooms(tree)
    print(f"rooms: {n_rooms} rooms (byte-identical passthrough)")

    n_sprites, n_frames = build_sprites(tree)
    print(f"sprites: {n_sprites} sprites, {n_frames} frames + meta.json synthesized with TPAG provenance")

    n_sounds = build_sounds(tree)
    print(f"sounds: {n_sounds} files + _groups.json verbatim assignment record")

    n_ts = build_tilesets(tree)
    print(f"tilesets: {n_ts} files (byte-identical pairs)")

    n_fonts = build_fonts(tree)
    print(f"fonts: {n_fonts} fonts (png+glyphs byte-identical, json synthesized w/ TPAG merge)")

    n_shaders = build_shaders(tree)
    print(f"shaders: {n_shaders} shader pairs (GLSL ES sources as vsh/fsh.glsl)")

    build_strings(tree)
    print("strings: strings.json (byte-identical)")

    build_textdb(tree)
    print("textdb: voidstranger_data.csv + decoded.csv (byte-identical)")

    n_paths = build_paths(tree)
    print(f"paths: {n_paths} path jsons (split)")

    n_bgs = build_backgrounds(tree)
    print(f"backgrounds: {n_bgs} json+png pairs (split; png shared with same-name tileset)")

    n_ext = build_extensions(tree)
    print(f"extensions: {n_ext} extension records")

    n_baseline = build_baseline(tree)
    print(f"baseline.json: {n_baseline} not-consumed files hash-pinned "
          f"(rebuild unsupported-edit detection, tree-format.md §7)")
    print(f"tree written: {tree}")
    print(f"copy stats: {_stats['linked']} hardlinked, {_stats['copied']} byte-copied, "
          f"{_stats['synthesized']} synthesized json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
