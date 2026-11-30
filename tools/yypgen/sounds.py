#!/usr/bin/env python3
"""sounds.py — sound .yy attribute restoration from donor truth (phase 3).

The scaffold's sound .yy files carry a blanket conversion configuration
(compression 0 / channelFormat 0 / bitDepth 1 / sampleRate 44100 on every
sound) — the SplitGM re-extraction default, NOT the donor project's authored
attributes. Two proven regressions follow (compile probe out/igor-p4regress,
2026-11-30):

1. music compression 0 (uncompressed): the asset compiler DECODES the ogg
   sources into raw PCM — compiled audiogroup_music.dat balloons to 1.26GB
   vs the donor's 166MB verbatim-ogg repack, a ~1.1GB disk/memory
   regression. compression 1 restores the verbatim copy: the manual states
   compressed mode "if the source audio is already OGG it will simply be
   copied over without being recompressed if the Conversion option is set
   to Automatic", and the compile probe verified byte-exact ogg payloads
   plus donor-matching SOND flags (102) afterwards.
2. sfx channelFormat 0 (mono) on 32 stereo sources: the compiler downmixes
   stereo wavs to mono — half-size payloads, audibly wrong output. The 217
   mono sources copy verbatim because their attributes happen to match.

Truth source: tree/sounds/_groups.json (the verbatim donor metadata —
flags bit 1 = compressed, plus per-sound sample_rate/channels recorded at
extraction and verified against the wav headers 217+32 exact).

Rules applied per sound:
  compression     1 when the donor SOND flags carry the compressed bit
                  (flags_raw bit 1, value 2 — compressed-in-dat semantics),
                  else 0
  channelFormat   0 mono / 1 stereo, from the source's channel count
  sampleRate      the source's rate (all 44100 in this game)
  bitDepth        1 (16-bit) — all sources are 16-bit; the field is
                  conversion-time-only and disabled for compressed sounds
  conversionMode  0 (Automatic) — untouched from scaffold, load-bearing
                  for the verbatim-copy semantics above
  compressionQuality untouched — only meaningful on recompression, which
                  Automatic conversion never triggers for these sources

Every sound .yy in the generated project must resolve to a tree truth
entry — an unresolvable one lands in report['unmapped'] (never silently
defaulted, M1 discipline). Missing truth fields equally loud.
"""

import json
import os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

COMPRESSED_BIT = 0x02  # donor SOND flags bit 1: compressed (music 0x66 vs sfx 0x65)


def _load_truth(tree_dir):
    meta_path = os.path.join(tree_dir, "sounds", "_groups.json")
    with open(meta_path, encoding="utf-8") as f:
        return json.load(f)


def _load_lenient(path):
    import re
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, doc):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")


def inject(project_dir, report, tree_dir=None):
    """Rewrite every sound .yy's conversion attributes from tree truth.

    Returns nothing; records into report:
      sounds_restored       count of .yy files rewritten
      sounds_already_ok     count already carrying the correct attributes
      unmapped              loud entries for .yy files without truth or
                            truth entries without a .yy (name/level)
    """
    tree_dir = tree_dir or os.path.join(REPO, "tree")
    truth = _load_truth(tree_dir)
    sounds_root = os.path.join(project_dir, "sounds")
    if not os.path.isdir(sounds_root):
        report.setdefault("unmapped", []).append(
            {"kind": "soundattrs", "file": "sounds/",
             "why": "generated project has no sounds/ directory"})
        return

    restored = 0
    already_ok = 0
    seen = set()
    for name in sorted(os.listdir(sounds_root)):
        yy_path = os.path.join(sounds_root, name, name + ".yy")
        if not os.path.isfile(yy_path):
            continue
        seen.add(name)
        if name not in truth:
            report.setdefault("unmapped", []).append(
                {"kind": "soundattrs", "file": name,
                 "why": "project sound absent from tree/sounds/_groups.json — "
                        "attributes undeterminable"})
            continue
        entry = truth[name]
        compressed = bool(entry["flags_raw"] & COMPRESSED_BIT)
        channels = entry.get("channels")
        rate = entry.get("sample_rate")
        if channels is None or rate is None:
            report.setdefault("unmapped", []).append(
                {"kind": "soundattrs", "file": name,
                 "why": "tree truth lacks channels/sample_rate — extraction "
                        "metadata incomplete"})
            continue
        want_compression = 1 if compressed else 0
        # channelFormat: 0 mono, 1 stereo (conversion-time output attribute —
        # verbatim WAV copy requires it to match the source, probe-proven on
        # 217 mono + 32 stereo sfx; 3D positional is a runtime concept this
        # game does not use)
        want_channelformat = 0 if channels == 1 else 1
        changed = False
        doc = _load_lenient(yy_path)
        if doc.get("compression") != want_compression:
            doc["compression"] = want_compression
            changed = True
        if doc.get("channelFormat") != want_channelformat:
            doc["channelFormat"] = want_channelformat
            changed = True
        if doc.get("sampleRate") != rate:
            doc["sampleRate"] = rate
            changed = True
        if changed:
            _write_json(yy_path, doc)
            restored += 1
        else:
            already_ok += 1

    missing = sorted(set(truth) - seen)
    for name in missing[:20]:
        report.setdefault("unmapped", []).append(
            {"kind": "soundattrs", "file": name,
             "why": "tree sound has no .yy in the generated project — "
                    "scaffold coverage gap"})
    report["sounds_restored"] = restored
    report["sounds_already_ok"] = already_ok
    report["sounds_missing_yy"] = len(missing)
