#!/usr/bin/env python3
"""Tree builder — assembles the canonical source tree (tree/) from decompiled/
extraction artifacts.

Format authority: docs/tree-format.md (PINNED, Task 3).

Task 3 scope (scaffold): creates the full section skeleton and writes
project.json — the gen8 config, texture groups, audio group table, extensions,
and the asset order arrays copied VERBATIM from decompiled/metadata/asset_indices.json
(index-stability pinning). Content population (gml, rooms, sprites, ...) is Task 4;
the layout test fails on content counts by design at this stage and passes on
structure + project.json.

Usage: python3 tools/treebuilder/build.py [--tree DIR] [--force]

The tree is gitignored (derived copyrighted content) — never commit it.
"""

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DECOMPILED = os.path.join(REPO, "decompiled")
METADATA = os.path.join(DECOMPILED, "metadata")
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


def load_metadata(name):
    path = os.path.join(METADATA, name)
    with open(path) as f:
        return json.load(f)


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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=DEFAULT_TREE, help="target tree directory")
    ap.add_argument("--force", action="store_true",
                    help="overwrite an existing tree (scaffold only replaces project.json "
                         "and creates missing dirs — never deletes content)")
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
        print(f"ERROR: {tree}/project.json already exists — pass --force to rebuild the scaffold", file=sys.stderr)
        return 2

    # Section skeleton.
    os.makedirs(tree, exist_ok=True)
    for section in SECTIONS:
        os.makedirs(os.path.join(tree, section), exist_ok=True)

    # project.json — the index-stability pin.
    project = build_project_json()
    project_path = os.path.join(tree, "project.json")
    with open(project_path, "w") as f:
        json.dump(project, f, indent=2, ensure_ascii=False)
        f.write("\n")

    counts = {k: (len(v) if isinstance(v, list) else v) for k, v in project["assetOrders"].items()}
    print(f"tree scaffold written: {tree}")
    print(f"  sections: {', '.join(SECTIONS)}")
    print(f"  project.json: format v{PROJECT_FORMAT_VERSION}, asset orders pinned verbatim "
          f"({', '.join(f'{k}={v}' for k, v in sorted(counts.items()))})")
    print("  content population is Task 4 — sections are empty by design at this stage")
    return 0


if __name__ == "__main__":
    sys.exit(main())
