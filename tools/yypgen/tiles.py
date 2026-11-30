#!/usr/bin/env python3
"""yypgen tile layer + tileset injection — task 5.

Consumes:
  tree/tilesets/<name>.json + <name>.png   extraction tileset metadata + sheets
  tree/rooms/<room>.json                   canonical complete room descriptions
  <outdir>/rooms/<room>/<room>.yy          scaffold rooms (copied by generate)

Produces:
  <outdir>/sprites/spr_<tileset>/          synthesized single-frame backing
                                           sprites (repacked borderless sheets)
  <outdir>/tilesets/<tileset>/             GMTileSet .yy resources
  <outdir>/rooms/<room>/<room>.yy          layer arrays fully regenerated from
                                           the tree (instance layers incl. the
                                           empty ones the scaffold dropped,
                                           GMRTileLayer, GMRBackgroundLayer)
  registrations in void_stranger.yyp resources + Folders and
  void_stranger.resource_order.

Tile stream format (controller-cracked 2026-11-28, verified exact on the
SnowState reference streams): alternating [count][data]. count < 0 repeats
the NEXT SINGLE value abs(count) times; count > 0 copies the NEXT count
values verbatim — and a copied empty inside a verbatim run stays data.
Empty cell in the stream = -2147483648 (0x80000000 signed); tree grids use
0 = empty. Nonzero tile ids pass through as literals, high flag bits
preserved.

Tileset sheets are border-inclusive in the extraction: pitch =
tileWidth + 2*outputBorderX. The IDE expects the backing sprite to be the
borderless source sheet and expands borders itself at compile time, so the
injection repacks: every tile's center crop copied losslessly into a
pitch=tileWidth sheet. Sep/xoff 0, matching the original compiled metadata
(tileSeparationX/Y = 0, verified extraction-side).
"""

import json
import os
import re
import shutil
import sys
import uuid

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")

EMPTY = -2147483648  # 0x80000000 as signed int32 — the .yy empty cell

_GUID_NS = uuid.uuid5(uuid.NAMESPACE_URL, "voidstranger-recomp/tiles")


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def _guid(seed):
    return str(uuid.uuid5(_GUID_NS, seed))


# ----------------------------------------------------------------------
# RLE codec — pure functions
# ----------------------------------------------------------------------

def decode_compressed(stream, width, height):
    """Decode a TileCompressedData stream into a grid of rows of raw stream
    values (empty stays -2147483648). Positional parsing: count<0 repeats the
    next single value abs(count) times; count>0 copies the next count values
    verbatim."""
    cells = []
    i = 0
    n = len(stream)
    while i < n:
        count = stream[i]
        i += 1
        if count < 0:
            if i >= n:
                raise ValueError("repeat count %d without following value" % count)
            cells.extend([stream[i]] * (-count))
            i += 1
        elif count > 0:
            if i + count > n:
                raise ValueError("copy count %d overruns stream" % count)
            cells.extend(stream[i:i + count])
            i += count
        # count == 0 is a no-op separator (never emitted, tolerated)
    total = width * height
    if len(cells) != total:
        raise ValueError("decoded %d cells, expected %d" % (len(cells), total))
    return [cells[r * width:(r + 1) * width] for r in range(height)]


def encode_compressed(grid):
    """Encode a grid of rows of raw stream values into TileCompressedData.
    Runs of length >= 2 become a repeat pair; everything else accumulates
    into verbatim copy segments. Never emits a literal 0-length segment."""
    flat = [v for row in grid for v in row]
    out = []
    literals = []
    i = 0
    n = len(flat)

    def flush_literals():
        if literals:
            out.append(len(literals))
            out.extend(literals)
            literals.clear()

    while i < n:
        v = flat[i]
        j = i + 1
        while j < n and flat[j] == v:
            j += 1
        run = j - i
        if run >= 2:
            flush_literals()
            out.append(-run)
            out.append(v)
        else:
            literals.append(v)
        i = j
    flush_literals()
    return out


def _to_stream_value(tree_value):
    """tree 0 -> EMPTY; other values pass through as signed int32 stream
    values (high-bit unsigned values become negative)."""
    if tree_value == 0:
        return EMPTY
    if tree_value >= 0x80000000:
        return tree_value - 0x100000000
    return tree_value


def _from_stream_value(stream_value):
    """inverse of _to_stream_value: EMPTY -> 0; negative non-empty values are
    high-bit unsigned tile data."""
    if stream_value == EMPTY:
        return 0
    if stream_value < 0:
        return stream_value + 0x100000000
    return stream_value


def encode_tree_grid(grid):
    """tree rows (0 = empty) -> TileCompressedData stream."""
    raw = [[_to_stream_value(v) for v in row] for row in grid]
    return encode_compressed(raw)


def decode_tree_grid(stream, width, height):
    """TileCompressedData stream -> tree rows (0 = empty)."""
    raw = decode_compressed(stream, width, height)
    return [[_from_stream_value(v) for v in row] for row in raw]


# ----------------------------------------------------------------------
# tileset backing sprite synthesis
# ----------------------------------------------------------------------

def png_dimensions(path):
    """PNG width/height from the IHDR without decoding."""
    with open(path, "rb") as f:
        head = f.read(33)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ValueError("not a png: %s" % path)
    import struct
    return struct.unpack(">II", head[16:24])


def repack_sheet(src_png, dst_png, tile_w, tile_h, border_x, border_y, columns):
    """Copy every grid cell's center crop out of the border-inclusive
    extraction sheet into a borderless sheet, same column count. Lossless:
    output borders are pure compiler padding, never authored pixels."""
    from PIL import Image
    src = Image.open(src_png).convert("RGBA")
    pitch_x, pitch_y = tile_w + 2 * border_x, tile_h + 2 * border_y
    if src.width % pitch_x or src.height % pitch_y:
        raise ValueError("%s dimensions %dx%d not a multiple of pitch %dx%d"
                         % (src_png, src.width, src.height, pitch_x, pitch_y))
    cols = columns
    rows = src.height // pitch_y
    dst = Image.new("RGBA", (cols * tile_w, rows * tile_h), (0, 0, 0, 0))
    for cy in range(rows):
        for cx in range(cols):
            box = (cx * pitch_x + border_x, cy * pitch_y + border_y,
                   cx * pitch_x + border_x + tile_w,
                   cy * pitch_y + border_y + tile_h)
            dst.paste(src.crop(box), (cx * tile_w, cy * tile_h))
    dst.save(dst_png)
    return (cols * tile_w, rows * tile_h)


def build_sprite_yy(name, width, height, frame_guid, layer_guid, keyframe_guid):
    """Single-frame sprite .yy in the modern shape — key order and key set
    mirrored from the scaffold's compile-proven sprites (mask_blank)."""
    return {
        "$GMSprite": "v2",
        "%Name": name,
        "bboxMode": 0,
        "bbox_bottom": height - 1,
        "bbox_left": 0,
        "bbox_right": width - 1,
        "bbox_top": 0,
        "collisionKind": 1,  # Rectangle — .yy numbering (Precise=0, Rectangle=1); backing sheets must not compile precise masks (donor sprites are all AxisAlignedRect), see generate.SEPMASKS_TO_COLLISION_KIND
        "collisionTolerance": 0,
        "DynamicTexturePage": False,
        "edgeFiltering": False,
        "For3D": False,
        "frames": [
            {
                "$GMSpriteFrame": "v1",
                "%Name": frame_guid,
                "name": frame_guid,
                "resourceType": "GMSpriteFrame",
                "resourceVersion": "2.0",
            }
        ],
        "gridX": 0,
        "gridY": 0,
        "height": height,
        "HTile": False,
        "layers": [
            {
                "$GMImageLayer": "",
                "%Name": layer_guid,
                "blendMode": 0,
                "displayName": "default",
                "isLocked": False,
                "name": layer_guid,
                "opacity": 100,
                "resourceType": "GMImageLayer",
                "resourceVersion": "2.0",
                "visible": True,
            }
        ],
        "name": name,
        "nineSlice": None,
        "origin": 9,
        "parent": {"name": "Sprites", "path": "folders/Sprites.yy"},
        "preMultiplyAlpha": False,
        "resourceType": "GMSprite",
        "resourceVersion": "2.0",
        "sequence": {
            "$GMSequence": "v1",
            "%Name": name,
            "autoRecord": True,
            "backdropHeight": 768,
            "backdropImageOpacity": 0.5,
            "backdropImagePath": "",
            "backdropWidth": 1366,
            "backdropXOffset": 0,
            "backdropYOffset": 0,
            "events": {
                "$KeyframeStore<MessageEventKeyframe>": "",
                "Keyframes": [],
                "resourceType": "KeyframeStore<MessageEventKeyframe>",
                "resourceVersion": "2.0",
            },
            "eventStubScript": None,
            "eventToFunction": {},
            "length": 1,
            "lockOrigin": False,
            "moments": {
                "$KeyframeStore<MomentsEventKeyframe>": "",
                "Keyframes": [],
                "resourceType": "KeyframeStore<MomentsEventKeyframe>",
                "resourceVersion": "2.0",
            },
            "name": name,
            "playback": 1,
            "playbackSpeed": 30,
            "playbackSpeedType": 0,
            "resourceType": "GMSequence",
            "resourceVersion": "2.0",
            "showBackdrop": True,
            "showBackdropImage": False,
            "timeUnits": 1,
            "tracks": [
                {
                    "$GMSpriteFramesTrack": "",
                    "builtinName": 0,
                    "events": [],
                    "inheritsTrackColour": True,
                    "interpolation": 1,
                    "isCreationTrack": False,
                    "keyframes": {
                        "$KeyframeStore<SpriteFrameKeyframe>": "",
                        "Keyframes": [
                            {
                                "$Keyframe<SpriteFrameKeyframe>": "",
                                "Channels": {
                                    "0": {
                                        "$SpriteFrameKeyframe": "",
                                        "Id": {
                                            "name": name,
                                            "path": "sprites/%s/%s.yy" % (name, name),
                                        },
                                        "resourceType": "SpriteFrameKeyframe",
                                        "resourceVersion": "2.0",
                                    }
                                },
                                "Disabled": False,
                                "id": keyframe_guid,
                                "IsCreationKey": False,
                                "Key": 0,
                                "Length": 1,
                                "resourceType": "Keyframe<SpriteFrameKeyframe>",
                                "resourceVersion": "2.0",
                                "Stretch": False,
                            }
                        ],
                        "resourceType": "KeyframeStore<SpriteFrameKeyframe>",
                        "resourceVersion": "2.0",
                    },
                    "modifiers": [],
                    "name": "frames",
                    "resourceType": "GMSpriteFramesTrack",
                    "resourceVersion": "2.0",
                    "spriteId": None,
                    "trackColour": 0,
                    "tracks": [],
                    "traits": 0,
                }
            ],
            "visibleRange": None,
            "volume": 1,
            "xorigin": 0,
            "yorigin": 0,
        },
        "swatchColours": None,
        "swfPrecision": 0.5,
        "textureGroupId": {"name": "Default", "path": "texturegroups/Default"},
        "type": 0,
        "VTile": False,
        "width": width,
    }


def reconstruct_animations(tile_ids, tile_count, items_per_tile):
    """Rebuild IDE tileAnimationFrames entries from the compiled tileIds
    blob. Layout is tile-major: tile t's frame f sits at ids[t*ipt + f].
    Animated cycles in Void Stranger are rotations of one shared cycle
    (phase-shifted starts); the canonical entry belongs to the leader tile —
    the cycle rotation starting at its minimum id, which is always the
    leader's own group, verbatim."""
    if items_per_tile <= 1:
        return []
    leaders = {}
    for t in range(tile_count):
        group = tile_ids[t * items_per_tile:(t + 1) * items_per_tile]
        if len(set(group)) > 1:
            lead = min(group)
            if group[0] == lead and lead not in leaders:
                leaders[lead] = group
    return [
        {
            "$GMTileAnimation": "",
            "%Name": "animation_%d" % (i + 1),
            "frames": list(frames),
            "name": "animation_%d" % (i + 1),
            "resourceType": "GMTileAnimation",
            "resourceVersion": "2.0",
        }
        for i, (lead, frames) in enumerate(sorted(leaders.items()))
    ]


def build_tileset_yy(meta, sprite_name):
    """GMTileSet .yy, modern key shape (LDtkParser/Moonleap real-project
    references, IDE 2024 era)."""
    name = meta["name"]
    anims = reconstruct_animations(meta["tileIds"], meta["tileCount"],
                                   meta["itemsPerTileCount"])
    if anims:
        speed = 1000000.0 / meta["frameLengthMicroseconds"]
    else:
        speed = 15.0  # IDE default; original static metadata is frameLength 66666us
    return {
        "$GMTileSet": "v1",
        "%Name": name,
        "autoTileSets": [],
        "macroPageTiles": {
            "SerialiseHeight": 0,
            "SerialiseWidth": 0,
            "TileSerialiseData": [],
        },
        "name": name,
        "out_columns": meta["tileColumns"],
        "out_tilehborder": meta["outputBorderX"],
        "out_tilevborder": meta["outputBorderY"],
        "parent": {"name": "Tilesets", "path": "folders/Tilesets.yy"},
        "resourceType": "GMTileSet",
        "resourceVersion": "2.0",
        "spriteId": {"name": sprite_name,
                     "path": "sprites/%s/%s.yy" % (sprite_name, sprite_name)},
        "spriteNoExport": True,
        "textureGroupId": {"name": "Default", "path": "texturegroups/Default"},
        "tileAnimationFrames": anims,
        "tileAnimationSpeed": speed,
        "tileHeight": meta["tileHeight"],
        "tilehsep": 0,
        "tilevsep": 0,
        "tileWidth": meta["tileWidth"],
        "tilexoff": 0,
        "tileyoff": 0,
        "tile_count": meta["tileCount"],
    }


# ----------------------------------------------------------------------
# room layer regeneration
# ----------------------------------------------------------------------

def build_instance(tree_inst, room):
    """GMRInstance in the scaffold's compile-proven v4 key shape."""
    iid = "inst_%08X" % tree_inst["instanceId"]
    return {
        "$GMRInstance": "v4",
        "%Name": iid,
        "colour": tree_inst["color"],
        "frozen": False,
        "hasCreationCode": bool(tree_inst.get("creationCode")),
        "ignore": False,
        "imageIndex": tree_inst["imageIndex"],
        "imageSpeed": tree_inst["imageSpeed"],
        "inheritCode": False,
        "inheritedItemId": None,
        "inheritItemSettings": False,
        "isDnd": False,
        "name": iid,
        "objectId": {
            "name": tree_inst["objectName"],
            "path": "objects/%s/%s.yy" % (tree_inst["objectName"], tree_inst["objectName"]),
        },
        "properties": [],
        "resourceType": "GMRInstance",
        "resourceVersion": "2.0",
        "rotation": tree_inst["rotation"],
        "scaleX": tree_inst["scaleX"],
        "scaleY": tree_inst["scaleY"],
        "x": tree_inst["x"],
        "y": tree_inst["y"],
    }


def _layer_base(name, depth):
    return {
        "depth": depth,
        "effectEnabled": True,
        "effectType": None,
        "gridX": 32,
        "gridY": 32,
        "hierarchyFrozen": False,
        "inheritLayerDepth": False,
        "inheritLayerSettings": False,
        "inheritSubLayers": True,
        "inheritVisibility": True,
        "layers": [],
        "name": name,
        "properties": [],
        "userdefinedDepth": False,
        "visible": True,
    }


def build_instance_layer(tree_layer, room):
    base = _layer_base(tree_layer["name"], tree_layer["depth"])
    layer = {"$GMRInstanceLayer": "", "%Name": tree_layer["name"]}
    layer.update(base)
    layer["instances"] = [build_instance(i, room) for i in tree_layer["instances"]]
    layer["resourceType"] = "GMRInstanceLayer"
    layer["resourceVersion"] = "2.0"
    return layer


def build_tile_layer(tree_layer):
    base = _layer_base(tree_layer["name"], tree_layer["depth"])
    layer = {"$GMRTileLayer": "", "%Name": tree_layer["name"]}
    layer.update(base)
    w, h = tree_layer["tilesWide"], tree_layer["tilesHigh"]
    layer["tiles"] = {
        "SerialiseHeight": h,
        "SerialiseWidth": w,
        "TileCompressedData": encode_tree_grid(tree_layer["tileData"]),
        "TileDataFormat": 1,
    }
    if tree_layer["tileset"] is None:
        # 56 layers across the extraction are empty (0x0) and tilesetless.
        # They exist in the original compiled rooms, so they are emitted
        # faithfully with a null tilesetId; the compile probe arbitrates.
        layer["tilesetId"] = None
    else:
        ts = tree_layer["tileset"]
        layer["tilesetId"] = {"name": ts, "path": "tilesets/%s/%s.yy" % (ts, ts)}
    layer["resourceType"] = "GMRTileLayer"
    layer["resourceVersion"] = "2.0"
    layer["x"] = tree_layer["xoffset"]
    layer["y"] = tree_layer["yoffset"]
    return layer


def build_background_layer(tree_layer):
    base = _layer_base(tree_layer["name"], tree_layer["depth"])
    layer = {"$GMRBackgroundLayer": "", "%Name": tree_layer["name"]}
    layer.update(base)
    bg = tree_layer["background"]
    layer["animationFPS"] = float(bg["animationSpeed"])
    layer["animationSpeedType"] = 0 if bg.get("animationSpeedType") == "FPS" else 1
    layer["colour"] = bg["color"]
    layer["hspeed"] = float(tree_layer["hspeed"])
    layer["htiled"] = bool(bg["tiledHorizontally"])
    layer["spriteId"] = None  # all extraction backgrounds are color-only; T6 owns sprites
    layer["stretch"] = bool(bg["stretch"])
    layer["userdefinedAnimFPS"] = False
    layer["resourceType"] = "GMRBackgroundLayer"
    layer["resourceVersion"] = "2.0"
    layer["vspeed"] = float(tree_layer["vspeed"])
    layer["vtiled"] = bool(bg["tiledVertically"])
    layer["x"] = tree_layer["xoffset"]
    layer["y"] = tree_layer["yoffset"]
    # visible: tree layer visibility (all true in this extraction)
    layer["visible"] = bool(tree_layer["visible"])
    return layer



def flattened_instance_ids(tree_room):
    """Layer-concatenated instance ids of a tree room (the pre-T7-order
    emission order — now only a fallback, never the authored truth)."""
    out = []
    for tl in tree_room["layers"]:
        if tl["type"] == "Instances":
            for inst in tl["instances"]:
                out.append(inst["instanceId"])
    return out


def build_creation_order(tree_room, creation_order=None):
    """The instanceCreationOrder the compiler must see for this room.

    The original data.win serializes a per-room flat GameObjects list whose
    order is the AUTHORED creation order — cross-layer and deliberate
    (obj_game FIRST in rm_0; divergent from layer concatenation in 613/659
    instance-bearing rooms). Probe-proven 2026-11-28 (out/igor-t7order): the
    compiler respects the .yy instanceCreationOrder verbatim, crossing
    layers — a reversed list compiled to a reversed GameObjects order.

    `creation_order` is the authored flat instance-id list from
    tree/roomcreationorder.json. When present it wins; when absent (legacy
    trees) the layer-concatenation fallback preserves old behavior. A
    present-but-inconsistent order (wrong id set, duplicates) is corruption
    and raises ValueError — the generation pipeline must never guess.
    """
    flat = flattened_instance_ids(tree_room)
    if creation_order is None:
        return list(flat)
    order = [int(v) for v in creation_order]
    if len(order) != len(set(order)):
        raise ValueError("%s: duplicate instance ids in authored creation order"
                         % tree_room["name"])
    if sorted(order) != sorted(flat):
        raise ValueError("%s: authored creation order id set != room layer "
                         "instances (%s vs %s)"
                         % (tree_room["name"], sorted(order)[:6], sorted(flat)[:6]))
    return order

def regenerate_room_layers(tree_room, yy, creation_order=None):
    """Replace yy's layer array with the canonical tree regeneration and
    rebuild instanceCreationOrder — the authored flat creation order from
    tree/roomcreationorder.json when provided, else the flattened per-layer
    fallback (T7-order: the authored order is compile-respected and crosses
    layers; the flat order was never correct-by-construction). Returns stats."""
    layers = []
    counts = {"instance": 0, "tile": 0, "background": 0}
    for tl in tree_room["layers"]:
        if tl["type"] == "Instances":
            layers.append(build_instance_layer(tl, tree_room["name"]))
            counts["instance"] += 1
        elif tl["type"] == "Tiles":
            layers.append(build_tile_layer(tl))
            counts["tile"] += 1
        elif tl["type"] == "Background":
            layers.append(build_background_layer(tl))
            counts["background"] += 1
        else:
            raise ValueError("unknown tree layer type %s in %s"
                             % (tl["type"], tree_room["name"]))
    yy["layers"] = layers
    room = tree_room["name"]
    order = build_creation_order(tree_room, creation_order)
    yy["instanceCreationOrder"] = [
        {"name": "inst_%08X" % iid, "path": "rooms/%s/%s.yy" % (room, room)}
        for iid in order
    ]
    return counts


# ----------------------------------------------------------------------
# registration helpers
# ----------------------------------------------------------------------

def _insert_yyp_resources(yyp_path, entries, report):
    """Append resource id entries before the resources-array close, same
    textual style register_enum_decls uses."""
    s = open(yyp_path, encoding="utf-8").read()
    marker = '\n  ],\n  "resourceType": "GMProject"'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "resources-array end marker count %d != 1" % s.count(marker)})
        return False
    text = ""
    for name, rel in entries:
        text += (',\n    {\n      "id": {\n        "name": "%s",\n'
                 '        "path": "%s"\n      }\n    }' % (name, rel))
    s = s.replace(marker, text + marker)
    with open(yyp_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


def _append_resource_order(ro_path, entries, report):
    s = open(ro_path, encoding="utf-8").read()
    tail = "\n  ]\n}"
    if not s.endswith(tail):
        report["unmapped"].append(
            {"kind": "resource-order-structure", "file": "void_stranger.resource_order",
             "why": "file does not end with the expected array close"})
        return False
    ro = parse_lenient(ro_path)
    nxt = max(e["order"] for e in ro["ResourceOrderSettings"]) + 1
    text = ""
    for k, (name, rel) in enumerate(entries):
        text += (',\n    {\n      "name": "%s",\n      "order": %d,\n'
                 '      "path": "%s"\n    }' % (name, nxt + k, rel))
    s = s[:-len(tail)] + "," + text.lstrip(",") + tail
    with open(ro_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


def _register_tileset_folder(yyp_path, ro_path, outdir, report):
    """Add a Tilesets folder to the .yyp Folders list + resource_order
    FolderOrderSettings + the legacy folders/*.yy mirror file (scaffold
    convention)."""
    folder_yy = {
        "$GMFolder": "",
        "%Name": "Tilesets",
        "folderPath": "folders/Tilesets.yy",
        "name": "Tilesets",
        "resourceType": "GMFolder",
        "resourceVersion": "2.0",
    }
    _write_json(os.path.join(outdir, "folders", "Tilesets.yy"), folder_yy)

    s = open(yyp_path, encoding="utf-8").read()
    marker = '\n  ],\n  "ForcedPrefabProjectReferences"'
    if s.count(marker) != 1:
        report["unmapped"].append(
            {"kind": "yyp-structure", "file": "void_stranger.yyp",
             "why": "Folders-array end marker count %d != 1" % s.count(marker)})
        return False
    entry = (',\n    {\n      "$GMFolder": "",\n      "%Name": "Tilesets",\n'
             '      "folderPath": "folders/Tilesets.yy",\n      "name": "Tilesets",\n'
             '      "resourceType": "GMFolder",\n      "resourceVersion": "2.0"\n    }')
    s = s.replace(marker, entry + marker)
    with open(yyp_path, "w", encoding="utf-8") as f:
        f.write(s)

    s = open(ro_path, encoding="utf-8").read()
    fos_end = s.find('\n  ],\n  "ResourceOrderSettings"')
    if fos_end < 0:
        report["unmapped"].append(
            {"kind": "resource-order-structure", "file": "void_stranger.resource_order",
             "why": "FolderOrderSettings end not found"})
        return False
    ro = parse_lenient(ro_path)
    nxt = max(e["order"] for e in ro["FolderOrderSettings"]) + 1
    entry = (',\n    {\n      "name": "Tilesets",\n      "order": %d,\n'
             '      "path": "folders/Tilesets.yy"\n    }' % nxt)
    s = s[:fos_end] + entry + s[fos_end:]
    with open(ro_path, "w", encoding="utf-8") as f:
        f.write(s)
    return True


# ----------------------------------------------------------------------
# main entry
# ----------------------------------------------------------------------

def inject(project_dir, report, tree_dir=None):
    """Inject tilesets + regenerate room layers. Mutates project_dir in
    place; appends stats + loud unmapped entries into report."""
    tree_dir = tree_dir or TREE
    ts_dir = os.path.join(tree_dir, "tilesets")
    rooms_dir = os.path.join(tree_dir, "rooms")

    # ---- tilesets + backing sprites ----
    ts_names = sorted(os.path.splitext(f)[0]
                      for f in os.listdir(ts_dir) if f.endswith(".json"))
    created = 0
    for name in ts_names:
        meta = json.load(open(os.path.join(ts_dir, name + ".json"), encoding="utf-8"))
        png = os.path.join(ts_dir, name + ".png")
        if not os.path.isfile(png):
            report["unmapped"].append(
                {"kind": "tileset", "file": name, "why": "extraction png missing"})
            continue

        sprite_name = "spr_" + name
        spr_dir = os.path.join(project_dir, "sprites", sprite_name)
        if os.path.exists(spr_dir):
            shutil.rmtree(spr_dir)
        frame_guid = _guid("frame/" + sprite_name)
        layer_guid = _guid("layer/" + sprite_name)
        keyframe_guid = _guid("keyframe/" + sprite_name)
        os.makedirs(os.path.join(spr_dir, "layers", frame_guid), exist_ok=True)
        try:
            dims = repack_sheet(png, os.path.join(spr_dir, frame_guid + ".png"),
                                meta["tileWidth"], meta["tileHeight"],
                                meta["outputBorderX"], meta["outputBorderY"],
                                meta["tileColumns"])
        except ValueError as exc:
            report["unmapped"].append(
                {"kind": "tileset", "file": name, "why": "repack failed: %s" % exc})
            continue
        shutil.copyfile(os.path.join(spr_dir, frame_guid + ".png"),
                        os.path.join(spr_dir, "layers", frame_guid, layer_guid + ".png"))
        _write_json(os.path.join(spr_dir, sprite_name + ".yy"),
                    build_sprite_yy(sprite_name, dims[0], dims[1],
                                    frame_guid, layer_guid, keyframe_guid))

        ts_out = os.path.join(project_dir, "tilesets", name)
        os.makedirs(ts_out, exist_ok=True)
        _write_json(os.path.join(ts_out, name + ".yy"),
                    build_tileset_yy(meta, sprite_name))
        # output_tileset.png — the compile-time tile texture source. The asset
        # compiler reads ONLY this file for the BGND texture binding
        # (GMAssetCompiler SetFromResource: BitmapFileName = GetTilesetPath()
        # which is the literal "output_tileset.png" resolved inside the tileset
        # directory; missing file => tpagOffset 0 => tile layers draw nothing).
        # Layout is the border-INCLUSIVE padded sheet (pitch tileW+2*border per
        # axis, edge pixels duplicated into the border — identical to the
        # original compiled texture regions, which is exactly what the tree
        # extraction sheet already is, proven byte-exact vs the donor atlas).
        shutil.copyfile(png, os.path.join(ts_out, "output_tileset.png"))
        created += 1
    report["tilesets_created"] = created

    # ---- registration ----
    yyp_path = os.path.join(project_dir, "void_stranger.yyp")
    ro_path = os.path.join(project_dir, "void_stranger.resource_order")
    entries = []
    for name in ts_names:
        entries.append((name, "tilesets/%s/%s.yy" % (name, name)))
        entries.append(("spr_" + name, "sprites/spr_%s/spr_%s.yy" % (name, name)))
    if _insert_yyp_resources(yyp_path, entries, report) and \
            _append_resource_order(ro_path, entries, report):
        report["tilesets_registered"] = len(entries)
    _register_tileset_folder(yyp_path, ro_path, project_dir, report)

    # ---- room layer regeneration ----
    # T7-order: consume the authored creation-order table when the tree
    # carries it. Imported lazily — treebuilder is a sibling tool package,
    # not a yypgen module.
    sys.path.insert(0, os.path.join(REPO, "tools", "treebuilder"))
    try:
        import enrich_creation_order as _eco
        creation_orders = _eco.load_creation_orders(tree_dir)
    except ImportError:
        creation_orders = None
    if creation_orders is None:
        report["creation_order_source"] = "flat-layer fallback (no tree table)"
    else:
        report["creation_order_source"] = "tree/roomcreationorder.json"
    authored_rooms = 0
    tile_layers = 0
    instance_layers = 0
    background_layers = 0
    rooms_done = 0
    for rf in sorted(os.listdir(rooms_dir)):
        if not rf.endswith(".json"):
            continue
        tree_room = json.load(open(os.path.join(rooms_dir, rf), encoding="utf-8"))
        room = tree_room["name"]
        yy_path = os.path.join(project_dir, "rooms", room, room + ".yy")
        if not os.path.isfile(yy_path):
            report["unmapped"].append(
                {"kind": "tile-room", "file": rf,
                 "why": "room .yy missing in project — cannot inject layers"})
            continue
        room_order = creation_orders.get(room) if creation_orders else None
        if room_order is not None:
            authored_rooms += 1
        yy = parse_lenient(yy_path)
        counts = regenerate_room_layers(tree_room, yy, creation_order=room_order)
        tile_layers += counts["tile"]
        instance_layers += counts["instance"]
        background_layers += counts["background"]
        _write_json(yy_path, yy)
        rooms_done += 1
    report["rooms_regenerated"] = rooms_done
    report["rooms_authored_order"] = authored_rooms
    report["tile_layers_injected"] = tile_layers
    report["instance_layers_regenerated"] = instance_layers
    report["background_layers_injected"] = background_layers
