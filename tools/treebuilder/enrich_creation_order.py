#!/usr/bin/env python3
"""enrich_creation_order — merge the original data.win's authored per-room
instance creation order into the tree (task T7-order).

Background (probe-proven 2026-11-28, out/igor-t7order): the compiler respects
the .yy instanceCreationOrder verbatim, crossing layers — a reversed list
compiled to a reversed rm_0 GameObjects order. The original data.win's flat
GameObjects order is the AUTHORED creation order (obj_game FIRST in rm_0,
divergent from layer concatenation in 613/659 instance-bearing rooms). The
tree rooms are byte-identical passthroughs of the extraction (§1.5 contract,
pinned by test_tree_content) and must NOT be mutated, so the order lives in
its own canonical tree artifact: tree/roomcreationorder.json.

Consumes:
  a UTMT dump from tools/utmt/ExportInstanceOrder.csx run against the
  ORIGINAL data.win — per room the flat serialized GameObjects order.
  tree/rooms/*.json (read-only validation reference)

Produces:
  tree/roomcreationorder.json — {"version": 1, "source": ..., "rooms":
  {name: [instanceId, ...]}} covering EVERY tree room (empty list for rooms
  without instances).

Validation (hard errors — the generation pipeline consumes this table
blindly, so corruption must never reach it):
  * every tree room must appear in the dump;
  * per room, sorted(order) == sorted(layer-flattened tree instance ids);
  * no duplicate ids inside a room order.

Usage:
  INSTORDER_OUT=... UndertaleModCli load original/data.win -s tools/utmt/ExportInstanceOrder.csx
  python3 tools/treebuilder/enrich_creation_order.py <dump.json> [--tree DIR] [--out PATH]
Exit 0 = written, 1 = validation failure, 2 = harness error.
"""

import argparse
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")


def flattened_instance_ids(tree_room):
    """Layer-concatenated instance ids of a tree room."""
    out = []
    for layer in tree_room["layers"]:
        if layer["type"] == "Instances":
            for inst in layer["instances"]:
                out.append(inst["instanceId"])
    return out


def enrich(dump_path, tree_dir, out_path):
    """Validate the dump against the tree and write roomcreationorder.json.
    Returns stats. Raises ValueError on any validation failure."""
    with open(dump_path, encoding="utf-8") as f:
        dump = json.load(f)
    dump_rooms = {r["name"]: r.get("gameObjectOrder", []) for r in dump["rooms"]}

    rooms_dir = os.path.join(tree_dir, "rooms")
    tree_files = sorted(f for f in os.listdir(rooms_dir) if f.endswith(".json"))

    missing = []
    set_bad = []
    dup_bad = []
    orders = {}
    divergent = 0
    bearing = 0
    for rf in tree_files:
        room = os.path.splitext(rf)[0]
        with open(os.path.join(rooms_dir, rf), encoding="utf-8") as f:
            tree_room = json.load(f)
        flat = flattened_instance_ids(tree_room)
        if room not in dump_rooms:
            missing.append(room)
            continue
        order = [int(v) for v in dump_rooms[room]]
        if len(order) != len(set(order)):
            dup_bad.append(room)
        if sorted(order) != sorted(flat):
            set_bad.append((room, "order ids %s vs layer ids %s"
                           % (sorted(order)[:6], sorted(flat)[:6])))
        orders[room] = order
        if flat:
            bearing += 1
        if order != flat:
            divergent += 1

    problems = []
    if missing:
        problems.append("rooms missing from dump: %s" % missing[:5])
    if dup_bad:
        problems.append("duplicate instance ids in order: %s" % dup_bad[:5])
    if set_bad:
        problems.append("order/layer set mismatch: %s" % set_bad[:3])
    if problems:
        raise ValueError("creation-order enrichment validation failed: %s"
                         % "; ".join(problems))

    doc = {
        "version": 1,
        "source": os.path.basename(dump_path),
        "provenance": "ExportInstanceOrder.csx dump of original data.win — "
                      "flat serialized GameObjects order (authored creation order)",
        "rooms": orders,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, sort_keys=True)
        f.write("\n")

    return {
        "rooms_enriched": len(orders),
        "rooms_instance_bearing": bearing,
        "rooms_divergent": divergent,
        "out": out_path,
    }


def load_creation_orders(tree_dir):
    """Read tree/roomcreationorder.json -> {room: [instanceId]}. None when absent."""
    path = os.path.join(tree_dir, "roomcreationorder.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    return {room: list(ids) for room, ids in doc.get("rooms", {}).items()}


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("dump", help="ExportInstanceOrder.csx JSON dump of the original data.win")
    ap.add_argument("--tree", default=TREE)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    tree_dir = args.tree
    out_path = args.out or os.path.join(tree_dir, "roomcreationorder.json")
    try:
        stats = enrich(args.dump, tree_dir, out_path)
    except ValueError as exc:
        print("FAIL - %s" % exc)
        return 1
    print("enriched %d rooms (%d instance-bearing, %d divergent from layer order) -> %s"
          % (stats["rooms_enriched"], stats["rooms_instance_bearing"],
             stats["rooms_divergent"], stats["out"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
