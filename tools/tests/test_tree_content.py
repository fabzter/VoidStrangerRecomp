#!/usr/bin/env python3
"""Tree content test — canonical source tree CONTENT verification.

The layout test (test_tree_layout.py) verifies structure and counts; this test
verifies the bytes and metadata contracts of docs/tree-format.md §1:

  (a) gml   — every tree/gml/<entry>.gml byte-identical to its
              decompiled/code/CodeEntries/ source, or — after Task 6
              enrichment — reverse-enrichable to byte-identical through
              tree/gml/_enrichment.json (§1.1 + Ledger Ruling 2)
  (b) sprites — meta.json targetX/Y (and per-frame TPAG rects) match the
              TPAG extraction metadata for a deterministic sample of 20
              sprites including multi-frame and non-uniform-target ones;
              frame pngs byte-identical; contracted schema keys present
  (c) sounds — every sound decodes (wav via wave module, ogg via file magic
              + size > 0), is byte-identical to its decompiled/audio/ source,
              and sounds/_groups.json carries the sound's verbatim entry from
              decompiled/metadata/sounds.json (audiogroup assignment record)
  (d) shaders — vsh/fsh pairs exist for every shader dir (7 at extraction
              time — count derived from disk, never hardcoded, Ruling 1),
              non-empty, byte-identical to the GLSL_ES_* extraction sources
  (e) rooms — count matches the decompiled/metadata/rooms/ inventory (661 at
              extraction time), every room byte-identical, tile layer data
              present in rooms that use tiles (rm_0-family sample-verified)

Beyond the Task-4 brief minimum, the passthrough contracts of §1.5 are also
verified byte-exact: tilesets, font pngs/glyph csvs, strings, both textdb
csvs — and the split/synthesized sections (paths, backgrounds, extensions,
font json TPAG merge) are schema-checked. Complete coverage is the bar.

Counts are never hardcoded: the decompiled/ on-disk inventory is the ground
truth (Ledger Ruling 1). Reporting style matches the repo's other harnesses:
every check evaluated and reported (no fail-fast), verdict + evidence/failures
printed and written to out/tree-content-result.json.

Exit 0 = PASS, 1 = FAIL, 2 = harness error.

Usage: python3 tools/tests/test_tree_content.py
"""

import json
import os
import random
import sys
import wave

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")
DECOMPILED = os.path.join(REPO, "decompiled")
METADATA = os.path.join(DECOMPILED, "metadata")
ORIGINAL = os.path.join(REPO, "original")

# Deterministic sprite sample size (brief: 20, incl. multi-frame).
SPRITE_SAMPLE_SIZE = 20

# Contracted sprite meta.json keys (docs/tree-format.md §1.3).
META_TOP_KEYS = {"name", "targetX", "targetY", "targetW", "targetH",
                 "frames", "speed", "type", "textureGroup", "props"}
META_FRAME_KEYS = {"index", "file", "sourceX", "sourceY", "sourceW", "sourceH",
                   "targetX", "targetY", "targetW", "targetH",
                   "texturePage", "tpagIndex", "boundingW", "boundingH"}
META_PROPS_KEYS = {"width", "height", "originX", "originY",
                   "marginLeft", "marginRight", "marginTop", "marginBottom",
                   "bboxMode", "separateMasks", "transparent", "smooth",
                   "preload", "playbackSpeedType"}


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def main():
    if not os.path.isdir(DECOMPILED):
        print(f"HARNESS ERROR: decompiled/ not found at {DECOMPILED} — "
              "the extraction inventory is the ground truth for this test", file=sys.stderr)
        return 2

    failures = []
    evidence = []

    def ok(msg):
        evidence.append(msg)

    def bad(msg):
        failures.append(msg)

    tree_exists = os.path.isdir(TREE)
    if not tree_exists:
        print(f"HARNESS ERROR: tree/ does not exist at {TREE} — run tools/treebuilder/build.py first",
              file=sys.stderr)
        return 2

    # ------------------------------------------------------------------
    # (a) GML byte-identity — full corpus, through the enrichment reverse map
    #     (Ledger Ruling 2 / §1.1: byte-identity applies to the pre-enrichment
    #     baseline; after Task 6 the canonical store IS enriched GML and
    #     byte-exact provenance is proven by reverse-enriching through
    #     tree/gml/_enrichment.json)
    #
    #     Phase-3 enum canonicalization addendum (2026-11-28): the canon pass
    #     STRIPS inline enum declarations and REWRITES UnknownEnum.Value_N
    #     references in 466 files — transforms the enrichment reverse map
    #     cannot represent (stripped declaration blocks destroy positional
    #     information irreversibly, and canon edits shift every downstream
    #     reverse-map offset). For files recorded in the enum_canon
    #     provenance section, extraction-anchored reverse verification is
    #     therefore IMPOSSIBLE BY CONSTRUCTION. Their integrity is verified
    #     instead through the enum_canon sha256_post anchors (the tree bytes
    #     must be exactly what the deterministic transform wrote — a
    #     tamper/drift regression anchor) plus the corpus invariants of
    #     test_enum_canon_corpus.py. Semantic correctness of the transform
    #     is proven by the data.win differential gate, not by byte provenance.
    #     Files OUTSIDE the canon provenance keep full extraction-anchored
    #     verification, unchanged — non-enum content is untouched by the
    #     canon pass (proven by the untouched-byte-identity check inside the
    #     apply pass itself).
    # ------------------------------------------------------------------
    entries_dir = os.path.join(DECOMPILED, "code", "CodeEntries")
    entries = sorted(f for f in os.listdir(entries_dir) if f.endswith(".gml"))

    enrich_map_path = os.path.join(TREE, "gml", "_enrichment.json")
    enrich_files = {}
    canon_files = {}
    reverse_fn = None
    if os.path.isfile(enrich_map_path):
        try:
            _emap = json.load(open(enrich_map_path))
            enrich_files = _emap.get("files", {})
            canon_files = (_emap.get("enum_canon") or {}).get("files", {})
            # task-9 layering: the enum_beautify pass rewrote a subset of the
            # canon files promoting unknownvalue references to semantic
            # families — its sha256_post anchors govern those files; the canon
            # anchor documents the intermediate pre-beautify state by design.
            beautify_files = (_emap.get("enum_beautify") or {}).get("files", {})
            sys.path.insert(0, os.path.join(REPO, "tools", "treebuilder"))
            import enrich as _enrich_mod
            reverse_fn = _enrich_mod.reverse_enrich_bytes
        except Exception as ex:
            bad(f"gml: _enrichment.json present but unloadable: {ex}")
            enrich_files = {}

    gml_missing, gml_divergent, gml_verified = [], [], 0
    gml_enriched_verified, gml_reverse_bad = 0, []
    gml_canon_verified, gml_canon_bad = 0, []
    for entry in entries:
        src = os.path.join(entries_dir, entry)
        dst = os.path.join(TREE, "gml", entry)
        if not os.path.isfile(dst):
            gml_missing.append(entry)
            continue
        tree_bytes = read_bytes(dst)
        if entry in canon_files or entry in beautify_files:
            # enum-canonicalized file: extraction-anchored reverse verification
            # is impossible by construction (see the addendum above). Verify the
            # sha256_post provenance anchor instead — the tree bytes must be
            # exactly what the deterministic transform wrote. Layering rule:
            # a file the beautify pass rewrote is anchored by the BEAUTIFY
            # post-hash; otherwise the canon anchor governs.
            import hashlib as _hl
            if entry in beautify_files:
                post = beautify_files[entry].get("sha256_post")
                anchor_layer = "enum_beautify"
            else:
                post = canon_files[entry].get("sha256_post")
                anchor_layer = "enum_canon"
            if post and post == _hl.sha256(tree_bytes).hexdigest():
                gml_canon_verified += 1
            else:
                gml_canon_bad.append(entry + " (drifted from %s sha256_post anchor)" % anchor_layer)
            continue
        if read_bytes(src) == tree_bytes:
            if entry in enrich_files:
                # enriched per the map yet byte-identical to extraction —
                # the reverse map claims edits that are not there
                gml_reverse_bad.append(entry + " (in reverse map but byte-identical)")
            else:
                gml_verified += 1
            continue
        # divergent bytes: legal ONLY via the enrichment reverse map
        if entry in enrich_files and reverse_fn is not None:
            try:
                restored = reverse_fn(tree_bytes, enrich_files[entry])
            except Exception as ex:
                gml_reverse_bad.append(f"{entry} (reverse-enrich error: {ex})")
                continue
            if restored == read_bytes(src):
                gml_enriched_verified += 1
            else:
                gml_reverse_bad.append(entry + " (reverse-enriched bytes != extraction)")
        else:
            gml_divergent.append(entry)
    if gml_missing:
        bad(f"gml: {len(gml_missing)} entries missing from tree (first: {gml_missing[0]})")
    if gml_divergent:
        bad(f"gml: {len(gml_divergent)} entries neither byte-identical nor covered by the "
            f"enrichment reverse map (first: {gml_divergent[0]}) — §1.1 violated")
    if gml_reverse_bad:
        bad(f"gml: {len(gml_reverse_bad)} entries fail reverse-enrichment against the extraction "
            f"(first: {gml_reverse_bad[0]}) — the enrichment reverse map is not byte-exact")
    if gml_canon_bad:
        bad(f"gml: {len(gml_canon_bad)} enum-canonicalized entries drifted from their enum_canon "
            f"sha256_post anchors (first: {gml_canon_bad[0]}) — tree mutated after the canon pass")
    if not gml_missing and not gml_divergent and not gml_reverse_bad and not gml_canon_bad:
        if canon_files:
            ok(f"gml provenance verified for all entries: {gml_verified} byte-identical (unenriched), "
               f"{gml_enriched_verified} reverse-enriched byte-exact through _enrichment.json, "
               f"{gml_canon_verified} enum-canonicalized entries sha256-anchor-verified "
               "(extraction-anchored reversal impossible by construction for stripped decls — "
               "see the enum-canonicalization addendum)")
        elif enrich_files:
            ok(f"gml provenance verified for all entries: {gml_verified} byte-identical (unenriched), "
               f"{gml_enriched_verified} reverse-enriched byte-exact through _enrichment.json")
        else:
            ok(f"gml byte-identity verified for all {gml_verified} entries (pre-enrichment baseline)")

    # ------------------------------------------------------------------
    # (b) sprites — meta.json TPAG fidelity for the FULL corpus (byte-exact
    #     provenance is the bar: a sample-only check cannot see tampering or
    #     builder divergence in unsampled sprites), with a deterministic
    #     sample of 20 incl. multi-frame/non-uniform-target sprites retained
    #     for detailed per-sprite failure reporting.
    # ------------------------------------------------------------------
    sprites_dir = os.path.join(DECOMPILED, "sprites")
    sprite_names = sorted(d for d in os.listdir(sprites_dir)
                          if os.path.isdir(os.path.join(sprites_dir, d)))
    tex_groups = json.load(open(os.path.join(METADATA, "texture_groups.json")))
    sprite_group = {}
    for g in tex_groups:
        for s in g["sprites"]:
            sprite_group[s] = g["name"]

    # Pre-scan: classify multi-frame / non-uniform-target sprites for sampling.
    sprite_jsons = {}
    multi_frame, nonuniform, single = [], [], []
    for name in sprite_names:
        try:
            sd = json.load(open(os.path.join(sprites_dir, name, name + ".json")))
        except Exception:
            bad(f"sprite {name}: extraction json unreadable — inventory premise broken")
            continue
        sprite_jsons[name] = sd
        frames = sd.get("frames", [])
        if len(frames) > 1:
            multi_frame.append(name)
            rects = {(f["texture"]["targetX"], f["texture"]["targetY"],
                      f["texture"]["targetWidth"], f["texture"]["targetHeight"]) for f in frames}
            if len(rects) > 1:
                nonuniform.append(name)
        else:
            single.append(name)

    rng = random.Random(20261127)  # fixed seed: deterministic sample across runs
    sample = sorted(nonuniform[:4])
    remaining = SPRITE_SAMPLE_SIZE - len(sample)
    pool_multi = sorted(set(multi_frame) - set(sample))
    pool_single = list(single)
    rng.shuffle(pool_multi)
    rng.shuffle(pool_single)
    n_multi = min(len(pool_multi), remaining // 2)
    sample += sorted(pool_multi[:n_multi])
    sample += sorted(pool_single[:SPRITE_SAMPLE_SIZE - len(sample)])
    sample = sorted(set(sample))[:SPRITE_SAMPLE_SIZE]
    sample_set = set(sample)
    n_nonuniform_in_sample = len(sample_set & set(nonuniform))
    ok(f"sprite sample: {len(sample)} sprites seeded deterministically (seed 20261127); "
       f"{n_nonuniform_in_sample} non-uniform multi-frame in sample, {len(nonuniform)} such sprites exist in corpus; "
       f"first: {', '.join(sorted(sample)[:5])}")

    def verify_sprite(name, detailed):
        """Verify one sprite's tree dir against extraction + TPAG provenance.
        Returns list of problem strings (empty = clean). When detailed is False
        only the first problem is returned (full-corpus aggregate reporting)."""
        problems = []

        def add(msg):
            problems.append(msg)
            return not detailed  # stop early in aggregate mode

        sd = sprite_jsons[name]
        meta_path = os.path.join(TREE, "sprites", name, "meta.json")
        if not os.path.isfile(meta_path):
            add("meta.json missing")
            return problems
        try:
            meta = json.load(open(meta_path))
        except Exception as ex:
            add(f"meta.json does not parse: {ex}")
            return problems

        # Schema shape.
        missing_keys = META_TOP_KEYS - set(meta.keys())
        if missing_keys and add(f"meta.json missing contracted keys {sorted(missing_keys)}"):
            return problems

        # TPAG fidelity: top-level target* = frame-0 texture target rect.
        frames_src = sd["frames"]
        f0 = frames_src[0]["texture"]
        for k_src, k_meta in (("targetX", "targetX"), ("targetY", "targetY"),
                              ("targetWidth", "targetW"), ("targetHeight", "targetH")):
            if meta.get(k_meta) != f0[k_src]:
                if add(f"top-level {k_meta}={meta.get(k_meta)} != frame-0 TPAG {k_src}={f0[k_src]}"):
                    return problems

        if meta.get("speed") != sd["playbackSpeed"]:
            if add(f"speed={meta.get('speed')} != extraction playbackSpeed={sd['playbackSpeed']}"):
                return problems
        if meta.get("type") != sd["spriteType"]:
            if add(f"type={meta.get('type')!r} != extraction spriteType={sd['spriteType']!r}"):
                return problems
        expected_group = sprite_group.get(name)
        if meta.get("textureGroup") != expected_group:
            if add(f"textureGroup={meta.get('textureGroup')!r} != texture_groups.json membership {expected_group!r}"):
                return problems
        if meta.get("name") != name:
            if add(f"meta name={meta.get('name')!r} != directory name"):
                return problems

        # Per-frame provenance + png byte-identity.
        meta_frames = meta.get("frames", [])
        if len(meta_frames) != len(frames_src):
            if add(f"meta frames count {len(meta_frames)} != extraction {len(frames_src)}"):
                return problems
        else:
            frame_problem_count = 0
            for fs in frames_src:
                fm = meta_frames[fs["index"]] if fs["index"] < len(meta_frames) else None
                if fm is None:
                    frame_problem_count += 1
                    if add(f"frame {fs['index']}: no meta frame entry at its index"):
                        return problems
                    continue
                fk = META_FRAME_KEYS - set(fm.keys())
                if fk:
                    frame_problem_count += 1
                    if add(f"frame {fs['index']}: missing keys {sorted(fk)}"):
                        return problems
                    continue
                tex = fs["texture"]
                pairs = [("sourceX", "sourceX"), ("sourceY", "sourceY"),
                         ("sourceWidth", "sourceW"), ("sourceHeight", "sourceH"),
                         ("targetX", "targetX"), ("targetY", "targetY"),
                         ("targetWidth", "targetW"), ("targetHeight", "targetH"),
                         ("boundingWidth", "boundingW"), ("boundingHeight", "boundingH"),
                         ("texturePage", "texturePage"), ("tpagIndex", "tpagIndex")]
                mismatch = None
                for src_k, meta_k in pairs:
                    if fm.get(meta_k) != tex[src_k]:
                        mismatch = f"frame {fs['index']}: {meta_k}={fm.get(meta_k)} != TPAG {src_k}={tex[src_k]}"
                        break
                if mismatch:
                    frame_problem_count += 1
                    if add(mismatch):
                        return problems
                expected_file = f"frame-{fs['index']}.png"
                if fm.get("file") != expected_file:
                    frame_problem_count += 1
                    if add(f"frame {fs['index']}: file={fm.get('file')!r} != {expected_file!r}"):
                        return problems
                # Frame png byte-identity: extraction <idx>.png -> tree frame-<idx>.png
                src_png = os.path.join(sprites_dir, name, f"{fs['index']}.png")
                dst_png = os.path.join(TREE, "sprites", name, expected_file)
                if not os.path.isfile(dst_png):
                    frame_problem_count += 1
                    if add(f"frame {fs['index']}: {expected_file} missing"):
                        return problems
                elif read_bytes(src_png) != read_bytes(dst_png):
                    frame_problem_count += 1
                    if add(f"frame {fs['index']}: png bytes diverge from extraction"):
                        return problems

        # props fidelity — the remaining lossless sprite fields.
        props = meta.get("props", {})
        for k in sorted(META_PROPS_KEYS):
            if k not in sd:
                continue  # extraction itself lacks the key; not a builder failure
            if props.get(k) != sd[k]:
                if add(f"props.{k}={props.get(k)!r} != extraction {sd[k]!r}"):
                    return problems
        missing_props = META_PROPS_KEYS - set(props.keys()) & set(sd.keys())
        if missing_props and add(f"props missing keys {sorted(missing_props)}"):
            return problems

        return problems

    # Full-corpus verification: every sprite; per-sprite failures aggregated,
    # detailed messages for the deterministic sample only.
    sprite_bad = {}
    sprite_clean = 0
    for name in sprite_names:
        if name not in sprite_jsons:
            continue
        problems = verify_sprite(name, detailed=(name in sample_set))
        if problems:
            sprite_bad[name] = problems
        else:
            sprite_clean += 1
    detailed_fail_count = 0
    for name in sorted(sprite_bad):
        msgs = sprite_bad[name]
        if name in sample_set:
            for m in msgs[:4]:
                bad(f"sprite {name}: {m}")
                detailed_fail_count += 1
        else:
            bad(f"sprite {name}: {msgs[0]}" + (f" (+{len(msgs) - 1} more)" if len(msgs) > 1 else ""))
    if not sprite_bad:
        ok(f"sprites: meta.json TPAG fidelity + schema + frame byte-identity verified for ALL "
           f"{sprite_clean} sprites (full corpus, not just the sample)")
    else:
        ok(f"sprites: {sprite_clean}/{len(sprite_jsons)} sprites verified clean, {len(sprite_bad)} failed")

    # ------------------------------------------------------------------
    # (c) sounds — decode + byte-identity + _groups.json verbatim entries
    # ------------------------------------------------------------------
    sounds_meta = json.load(open(os.path.join(METADATA, "sounds.json")))
    sound_entries = sounds_meta["sounds"]
    groups_path = os.path.join(TREE, "sounds", "_groups.json")
    tree_groups = None
    if os.path.isfile(groups_path):
        try:
            tree_groups = json.load(open(groups_path))
        except Exception as ex:
            bad(f"sounds/_groups.json does not parse: {ex}")
    else:
        bad("sounds/_groups.json missing")

    snd_decode_bad, snd_bytes_bad, snd_missing, snd_group_bad = [], [], [], []
    snd_ok_count = 0
    for entry in sound_entries:
        name = entry["name"]
        out_rel = entry["output_file"]  # e.g. audiogroup_music/msc_000.ogg
        src = os.path.join(DECOMPILED, "audio", out_rel)
        ext = os.path.splitext(out_rel)[1]
        dst = os.path.join(TREE, "sounds", name + ext)
        label = f"sound {name}"
        if not os.path.isfile(dst):
            snd_missing.append(name)
            continue
        # decode check
        decode_failed = False
        try:
            if ext == ".wav":
                with wave.open(dst, "rb") as w:
                    if w.getnframes() <= 0 and os.path.getsize(dst) <= 44:
                        raise ValueError("wav with zero frames and header-only size")
            elif ext == ".ogg":
                with open(dst, "rb") as f:
                    magic = f.read(4)
                if magic != b"OggS":
                    raise ValueError(f"bad ogg magic {magic!r}")
                if os.path.getsize(dst) <= 0:
                    raise ValueError("zero-size ogg")
            else:
                raise ValueError(f"unexpected extension {ext!r}")
        except Exception as ex:
            decode_failed = True
            snd_decode_bad.append(f"{name}: {ex}")
        # byte identity
        bytes_diverge = read_bytes(src) != read_bytes(dst)
        if bytes_diverge:
            snd_bytes_bad.append(name)
        # group assignment verbatim
        if tree_groups is not None:
            if name not in tree_groups:
                snd_group_bad.append(f"{name}: absent from _groups.json")
            elif tree_groups[name] != entry:
                snd_group_bad.append(f"{name}: _groups.json entry diverges from sounds.json verbatim entry")
        if not decode_failed and not bytes_diverge:
            snd_ok_count += 1
    if snd_missing:
        bad(f"sounds: {len(snd_missing)} missing from tree/sounds/ (first: {snd_missing[0]})")
    if snd_decode_bad:
        bad(f"sounds: {len(snd_decode_bad)} fail decode check (first: {snd_decode_bad[0]})")
    if snd_bytes_bad:
        bad(f"sounds: {len(snd_bytes_bad)} not byte-identical to extraction (first: {snd_bytes_bad[0]})")
    if snd_group_bad:
        bad(f"sounds: {len(snd_group_bad)} _groups.json assignment problems (first: {snd_group_bad[0]})")
    if tree_groups is not None:
        extra = sorted(set(tree_groups.keys()) - {e["name"] for e in sound_entries})
        if extra:
            bad(f"sounds: _groups.json has {len(extra)} entries not in extraction metadata (first: {extra[0]})")
    if not (snd_missing or snd_decode_bad or snd_bytes_bad or snd_group_bad):
        ok(f"sounds: all {len(sound_entries)} decode, byte-identical, group assignments verbatim")

    # ------------------------------------------------------------------
    # (d) shaders — vsh/fsh pairs, non-empty, byte-identical to GLSL ES sources
    # ------------------------------------------------------------------
    shaders_dir = os.path.join(DECOMPILED, "shaders")
    shader_names = sorted(d for d in os.listdir(shaders_dir)
                          if os.path.isdir(os.path.join(shaders_dir, d)))
    sh_ok = 0
    for name in shader_names:
        problems = []
        for src_name, dst_name in (("GLSL_ES_Vertex.txt", "vsh.glsl"),
                                   ("GLSL_ES_Fragment.txt", "fsh.glsl")):
            src = os.path.join(shaders_dir, name, src_name)
            dst = os.path.join(TREE, "shaders", name, dst_name)
            if not os.path.isfile(dst):
                problems.append(f"{dst_name} missing")
                continue
            content = read_bytes(dst)
            if len(content.strip()) == 0:
                problems.append(f"{dst_name} empty")
            if content != read_bytes(src):
                problems.append(f"{dst_name} bytes diverge from extraction {src_name}")
        if problems:
            bad(f"shader {name}: " + "; ".join(problems))
        else:
            sh_ok += 1
    if sh_ok == len(shader_names):
        ok(f"shaders: all {len(shader_names)} shader pairs present, non-empty, byte-identical to GLSL ES sources")

    # ------------------------------------------------------------------
    # (e) rooms — count vs inventory, byte-identity, tile layer presence
    #     sample-verified on rm_0-family
    # ------------------------------------------------------------------
    rooms_src_dir = os.path.join(METADATA, "rooms")
    room_files = sorted(f for f in os.listdir(rooms_src_dir) if f.endswith(".json"))
    tree_rooms_dir = os.path.join(TREE, "rooms")
    tree_room_files = sorted(f for f in os.listdir(tree_rooms_dir)
                             if f.endswith(".json")) if os.path.isdir(tree_rooms_dir) else []
    if len(tree_room_files) != len(room_files):
        bad(f"rooms: tree has {len(tree_room_files)} room JSONs, ground truth {len(room_files)}")
    else:
        ok(f"rooms: count matches inventory ({len(room_files)})")
    rm_bytes_bad = []
    for rf in room_files:
        src = os.path.join(rooms_src_dir, rf)
        dst = os.path.join(tree_rooms_dir, rf)
        if not os.path.isfile(dst):
            rm_bytes_bad.append(rf + " (missing)")
        elif read_bytes(src) != read_bytes(dst):
            rm_bytes_bad.append(rf)
    if rm_bytes_bad:
        bad(f"rooms: {len(rm_bytes_bad)} not byte-identical to extraction (first: {rm_bytes_bad[0]}) — "
            "§1.5 requires byte-identical passthrough")
    else:
        ok(f"rooms: byte-identity verified for all {len(room_files)} rooms")

    # Tile layer sample: rm_0-family rooms that use tiles must carry tile data.
    rm0_family = sorted(f for f in room_files if f.startswith("rm_0"))[:30]
    tile_checked = 0
    tile_rooms_with_tiles = 0
    for rf in rm0_family:
        dst = os.path.join(tree_rooms_dir, rf)
        if not os.path.isfile(dst):
            continue
        room = json.load(open(dst))
        tile_layers = [l for l in room.get("layers", []) if l.get("type") == "Tiles"]
        if not tile_layers:
            continue
        tile_rooms_with_tiles += 1
        problems = []
        for layer in tile_layers:
            td = layer.get("tileData")
            if td is None:
                problems.append(f"layer '{layer.get('name')}' has no tileData")
            elif not isinstance(td, list) or len(td) != layer.get("tilesHigh"):
                problems.append(f"layer '{layer.get('name')}': tileData rows "
                                f"{len(td) if isinstance(td, list) else 'n/a'} != tilesHigh {layer.get('tilesHigh')}")
            elif any(len(row) != layer.get("tilesWide") for row in td if isinstance(row, list)):
                problems.append(f"layer '{layer.get('name')}': tileData row width != tilesWide {layer.get('tilesWide')}")
            if not layer.get("tileset"):
                problems.append(f"layer '{layer.get('name')}' has no tileset reference")
        if problems:
            bad(f"room {rf}: " + "; ".join(problems[:3]))
        else:
            tile_checked += 1
    if tile_checked == tile_rooms_with_tiles and tile_rooms_with_tiles > 0:
        ok(f"rooms: tile layer data present and well-formed in all {tile_checked} sampled rm_0-family "
           f"tile-using rooms (of {len(rm0_family)} sampled)")
    elif tile_rooms_with_tiles == 0:
        bad(f"rooms: no rm_0-family sample room (of {len(rm0_family)}) uses tiles — "
            "sample-verify premise broken, investigate")

    # ------------------------------------------------------------------
    # §1.5 passthrough byte-exactness: tilesets, fonts (png+glyphs), strings, textdb
    # ------------------------------------------------------------------
    ts_dir = os.path.join(DECOMPILED, "tilesets")
    ts_bad = []
    for f in sorted(os.listdir(ts_dir)):
        src = os.path.join(ts_dir, f)
        dst = os.path.join(TREE, "tilesets", f)
        if not os.path.isfile(dst):
            ts_bad.append(f + " (missing)")
        elif read_bytes(src) != read_bytes(dst):
            ts_bad.append(f)
    if ts_bad:
        bad(f"tilesets: {len(ts_bad)} files missing/divergent (first: {ts_bad[0]})")
    else:
        ok(f"tilesets: all files byte-identical")

    fonts_dir = os.path.join(DECOMPILED, "fonts")
    font_names = sorted(f[:-4] for f in os.listdir(fonts_dir) if f.endswith(".png"))
    ft_bad = []
    for name in font_names:
        for fname in (name + ".png", "glyphs_" + name + ".csv"):
            src = os.path.join(fonts_dir, fname)
            dst = os.path.join(TREE, "fonts", fname)
            if not os.path.isfile(dst):
                ft_bad.append(fname + " (missing)")
            elif read_bytes(src) != read_bytes(dst):
                ft_bad.append(fname)
        if not os.path.isfile(os.path.join(TREE, "fonts", name + ".json")):
            ft_bad.append(name + ".json missing (synthesized font json)")
    if ft_bad:
        bad(f"fonts: {len(ft_bad)} problems (first: {ft_bad[0]})")
    else:
        ok(f"fonts: all pngs + glyph csvs byte-identical, synthesized jsons present for {len(font_names)} fonts")

    # font json TPAG merge: sample-verify first 3 fonts have summary keys + texture provenance
    fonts_summary = json.load(open(os.path.join(fonts_dir, "fonts_summary.json")))
    tpag = json.load(open(os.path.join(METADATA, "texture_page_items.json")))
    summary_by_name = {f["name"]: f for f in fonts_summary}
    ftj_checked = 0
    for name in font_names[:3]:
        p = os.path.join(TREE, "fonts", name + ".json")
        if not os.path.isfile(p):
            continue
        fj = json.load(open(p))
        problems = []
        summ = summary_by_name.get(name)
        if summ is None:
            continue
        for k in ("emSize", "bold", "italic", "glyphCount", "scaleX", "scaleY"):
            if fj.get(k) != summ.get(k):
                problems.append(f"{k}={fj.get(k)!r} != fonts_summary {summ.get(k)!r}")
        if "texture" not in fj:
            problems.append("no texture provenance merged (TPAG)")
        else:
            tex = fj["texture"]
            idx = tex.get("index")
            if idx is None or idx >= len(tpag["items"]) or tpag["items"][idx].get("index") != idx:
                problems.append(f"texture.index {idx} not a valid TPAG item index")
            elif not any(o.get("type") == "font" and o.get("name") == name
                         for o in tpag["items"][idx].get("owners", [])):
                problems.append(f"texture.index {idx} TPAG item not owned by font {name}")
        if problems:
            bad(f"font json {name}: " + "; ".join(problems))
        else:
            ftj_checked += 1
    if ftj_checked == 3:
        ok("fonts: synthesized json carries fonts_summary keys + valid TPAG provenance (3-font sample)")

    strings_src = os.path.join(DECOMPILED, "strings", "strings.json")
    strings_dst = os.path.join(TREE, "strings", "strings.json")
    if not os.path.isfile(strings_dst):
        bad("strings/strings.json missing")
    elif read_bytes(strings_src) != read_bytes(strings_dst):
        bad("strings/strings.json not byte-identical to extraction")
    else:
        ok("strings: strings.json byte-identical")

    for src_path, dst_rel, label in (
        (os.path.join(ORIGINAL, "voidstranger_data.csv"), "textdb/voidstranger_data.csv", "encoded companion csv"),
        (os.path.join(DECOMPILED, "script_grid_decoded.csv"), "textdb/decoded.csv", "decoded textdb"),
    ):
        dst = os.path.join(TREE, dst_rel)
        if not os.path.isfile(dst):
            bad(f"{dst_rel} missing ({label})")
        elif read_bytes(src_path) != read_bytes(dst):
            bad(f"{dst_rel} not byte-identical to source {os.path.relpath(src_path, REPO)}")
        else:
            ok(f"textdb: {dst_rel} byte-identical ({label})")

    # Donor-inode independence (C2 regression): the encoded csv is sourced from
    # original/ ITSELF. A hardlink would share the pristine donor's inode, and a
    # truncate-in-place edit of the tree file would corrupt original/ — bricking
    # the sha256 donor gate. build.py must COPY donor-sourced files, never link.
    tree_csv_st = os.stat(os.path.join(TREE, "textdb", "voidstranger_data.csv"))
    orig_csv_st = os.stat(os.path.join(ORIGINAL, "voidstranger_data.csv"))
    if tree_csv_st.st_ino == orig_csv_st.st_ino:
        bad("textdb/voidstranger_data.csv SHARES AN INODE with original/voidstranger_data.csv — "
            "in-place edits would corrupt the pristine donor (build.py must copy, not hardlink)")
    else:
        ok("textdb: voidstranger_data.csv inode-independent of the pristine donor (copy, not hardlink)")

    # ------------------------------------------------------------------
    # baseline.json — the as-built hash manifest of not-consumed tree files
    # (docs/tree-format.md §7). The rebuilder hash-diffs these to loud-report
    # edits that cannot land; the manifest must exist, cover the watch surface,
    # and hash-match the tree as built. A mismatch here means either an edit
    # (which the byte-exactness checks above also catch) or builder drift.
    # ------------------------------------------------------------------
    import hashlib
    baseline_path = os.path.join(TREE, "baseline.json")
    if not os.path.isfile(baseline_path):
        bad("baseline.json missing — the rebuild cannot detect unsupported-section edits without it")
    else:
        try:
            baseline = json.load(open(baseline_path))
            bfiles = baseline.get("files", {})
            bl_problems = []
            if not bfiles:
                bl_problems.append("files map empty")
            for required_key in ("project.json", "textdb/decoded.csv"):
                if required_key not in bfiles:
                    bl_problems.append(f"{required_key} absent from the watch manifest")
            n_frames = sum(1 for k in bfiles if k.startswith("sprites/") and "/frame-" in k)
            if n_frames == 0:
                bl_problems.append("no sprite frame PNGs in the watch manifest")
            if "textdb/voidstranger_data.csv" in bfiles:
                bl_problems.append("textdb/voidstranger_data.csv IS watched but the csv is consumed — "
                                   "watch rules diverged from the consumption contract")
            mismatches = []
            missing_watched = []
            for rel, expected in bfiles.items():
                full = os.path.join(TREE, rel.replace("/", os.sep))
                if not os.path.isfile(full):
                    missing_watched.append(rel)
                    continue
                h = hashlib.sha256()
                with open(full, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
                if h.hexdigest() != expected:
                    mismatches.append(rel)
            if bl_problems:
                bad("baseline.json schema/coverage: " + "; ".join(bl_problems))
            elif missing_watched or mismatches:
                bad(f"baseline.json drift: {len(missing_watched)} watched files missing "
                    f"(first: {(missing_watched or ['-'])[0]}), {len(mismatches)} hash-mismatched "
                    f"(first: {(mismatches or ['-'])[0]}) — edit or builder drift")
            else:
                ok(f"baseline.json: {len(bfiles)} not-consumed files hash-verified "
                   f"({n_frames} sprite frames), watch rules consistent with the consumption contract")
        except Exception as ex:
            bad(f"baseline.json does not parse: {ex}")

    # ------------------------------------------------------------------
    # Split/synthesized sections: paths, backgrounds, extensions
    # ------------------------------------------------------------------
    paths_meta = json.load(open(os.path.join(METADATA, "paths.json")))
    for p in paths_meta:
        dst = os.path.join(TREE, "paths", p["name"] + ".json")
        if not os.path.isfile(dst):
            bad(f"paths/{p['name']}.json missing")
        else:
            try:
                if json.load(open(dst)) != p:
                    bad(f"paths/{p['name']}.json content diverges from paths.json entry")
                else:
                    ok(f"paths: {p['name']}.json matches extraction entry verbatim")
            except Exception as ex:
                bad(f"paths/{p['name']}.json does not parse: {ex}")

    backgrounds_meta = json.load(open(os.path.join(METADATA, "backgrounds.json")))
    bg_json_ok, bg_png_ok = 0, 0
    for b in backgrounds_meta:
        dst = os.path.join(TREE, "backgrounds", b["name"] + ".json")
        if not os.path.isfile(dst):
            bad(f"backgrounds/{b['name']}.json missing")
        else:
            try:
                if json.load(open(dst)) != b:
                    bad(f"backgrounds/{b['name']}.json content diverges from backgrounds.json entry")
                else:
                    bg_json_ok += 1
            except Exception as ex:
                bad(f"backgrounds/{b['name']}.json does not parse: {ex}")
        # png shared with same-name tileset (byte compare against tileset extraction png)
        src_png = os.path.join(ts_dir, b["name"] + ".png")
        dst_png = os.path.join(TREE, "backgrounds", b["name"] + ".png")
        if not os.path.isfile(dst_png):
            bad(f"backgrounds/{b['name']}.png missing")
        elif os.path.isfile(src_png) and read_bytes(src_png) != read_bytes(dst_png):
            bad(f"backgrounds/{b['name']}.png bytes diverge from tileset png of same name")
        else:
            bg_png_ok += 1
    if bg_json_ok == len(backgrounds_meta) and bg_png_ok == len(backgrounds_meta):
        ok(f"backgrounds: all {len(backgrounds_meta)} json+png pairs verified")

    ext_meta = json.load(open(os.path.join(METADATA, "extensions.json")))
    for e in ext_meta:
        dst = os.path.join(TREE, "extensions", e["name"].lower() + ".json")
        # extensions/steamworks.json — single extension record (Steamworks)
        if not os.path.isfile(dst):
            bad(f"extensions/{e['name'].lower()}.json missing")
        else:
            try:
                if json.load(open(dst)) != e:
                    bad(f"extensions/{e['name'].lower()}.json content diverges from extensions.json entry")
                else:
                    ok(f"extensions: {e['name'].lower()}.json matches extraction entry verbatim")
            except Exception as ex:
                bad(f"extensions/{e['name'].lower()}.json does not parse: {ex}")

    # ------------------------------------------------------------------
    verdict = "PASS" if not failures else "FAIL"
    result = {
        "verdict": verdict,
        "evidence": evidence,
        "failures": failures,
    }
    result_path = os.path.join(REPO, "out", "tree-content-result.json")
    os.makedirs(os.path.dirname(result_path), exist_ok=True)
    with open(result_path, "w") as f:
        json.dump(result, f, indent=2)

    print(f"\n=== VERDICT: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for f_ in failures:
        print(f"  - {f_}")
    print(f"result json: {result_path}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
