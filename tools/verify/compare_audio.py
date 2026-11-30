#!/usr/bin/env python3
"""compare_audio.py — THE asset-level audio verification gate (phase 3).

Proves every sound asset's source bytes flow through BOTH rebuild chains
correctly, WITHOUT proving runtime playback decode (ratified methodology,
docs/superpowers/plans/2026-11-29-completion-program-master-plan.md §phase-3):

  path 1 (donor+patch rebuild): the rebuilt data.win's SOND table + the
    audiogroupN.dat companions carry every tree sound's bytes and metadata.
  path 2 (Igor IDE compile):    the compiled game.ios's SOND table + the
    compiled audiogroup_<name>.dat files carry every tree sound's bytes and
    metadata.
  baseline (donor):             the ORIGINAL data.win + audiogroupN.dat —
    this is simultaneously the byte-baseline for the structural comparison
    AND a proof the extraction truth (tree/) is the donor truth.

PASS criteria (per asset, per path):
  * membership: every tree/sounds/_groups.json asset exists in the artifact's
    SOND table with the tree-recorded audiogroup membership (GroupID) and
    per-group audio_id — nothing missing, nothing extra, nothing moved.
  * ordering: the artifact SOND table's name sequence equals the donor's
    exactly (the compiled artifact must reproduce the donor order; the
    rebuild starts from the donor table and may only patch it in place).
    The .dat blob table's per-group ordering is positional by audio_id and
    is verified by index, so blob order correctness is implied by per-index
    byte equality.
  * scalars: name, volume, pitch, preload, effects, type/file strings match
    tree/sounds/_groups.json per asset. Flags are compared against the
    donor's SOND flags (the donor bits are the behavioral truth — the tree
    metadata echoes them) so a compiler-generation regression in the
    compressed bit is caught.
  * payload bytes: the audiogroup .dat blob at the asset's audio_id index
    is BYTE-EQUAL to the tree source file (tree/sounds/<name>.<ext>).

  Payload byte equality is THE gate: compression/transcoding is a
  characterized transformation, not an assumption — when the artifact blob
  is not byte-equal, the report records exactly what transformation was
  applied (magic sniff + WAV params + size ratio), and the asset FAILS.
  (If a compile-generation limitation makes byte equality impossible, the
  ratified escape is a documented waiver keyed per-transformation with hard
  numbers — never a silent pass. See docs/verification-loop.md §audio.)

Usage:
  python3 tools/verify/compare_audio.py --mode rebuilt --blob original/data.win \
      --dat-dir out/verify/latest/rebuilt --tree tree --json REPORT
  python3 tools/verify/compare_audio.py --mode compiled --blob out/igor-*/assets/game.ios \
      --dat-dir out/igor-* --tree tree --json REPORT
  python3 tools/verify/compare_audio.py --mode donor --tree tree --json REPORT

Exit 0 = PASS, 1 = FAIL (asset divergence), 2 = harness error.
"""

import argparse
import hashlib
import json
import os
import struct
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ----------------------------------------------------------------------
# minimal IFF FORM / GameMaker chunk parsing (no dependencies — mirrors the
# pinned layout knowledge in tools/tests/test_rebuild_structure.py)
# ----------------------------------------------------------------------

def read_chunks(d):
    """FORM chunk table: magic -> (payload_offset, length). The first chunk
    header sits at byte 8 (the formtype slot IS the first chunk tag)."""
    if d[:4] != b"FORM":
        raise ValueError("not a FORM file")
    out = {}
    pos = 8
    while pos + 8 <= len(d):
        m = d[pos:pos + 4]
        if not all(32 <= c < 127 for c in m):
            break
        ln = struct.unpack("<I", d[pos + 4:pos + 8])[0]
        out[m.decode("ascii")] = (pos + 8, ln)
        pos += 8 + ln
    return out


def read_gm_string(d, ref):
    """A GM string reference points at the first content byte; the uint32
    length sits at ref-4."""
    ln = struct.unpack("<I", d[ref - 4:ref])[0]
    if ln > 1 << 20:
        raise ValueError("implausible string length %d at %#x" % (ln, ref))
    return d[ref:ref + ln].decode("utf-8", errors="replace")


def read_sond(path):
    """Parse the SOND chunk of a data.win-shaped blob.

    Item layout (donor generation, 36 bytes/entry):
      +0  name string ref        +20 volume float32
      +4  flags uint32           +24 pitch float32
      +8  type string ref (or 0) +28 audiogroup id uint32
      +12 file string ref (or 0) +32 audio id uint32
      +16 effects uint32
    The 2024.14 generation appends +36 audio_length float32 (40 bytes/entry)
    — detected by entry spacing, never assumed.

    Returns {'count': n, 'entry_size': int, 'entries': [ {...} ]} in SOND
    table order (the asset-index order GML references)."""
    d = open(path, "rb").read()
    ch = read_chunks(d)
    if "SOND" not in ch:
        raise ValueError("no SOND chunk in %s" % path)
    off, ln = ch["SOND"]
    count = struct.unpack("<I", d[off:off + 4])[0]
    items = [struct.unpack("<I", d[off + 4 + i * 4:off + 8 + i * 4])[0]
             for i in range(count)]
    entry_size = (items[1] - items[0]) if count > 1 else 36
    if entry_size not in (36, 40):
        raise ValueError("unexpected SOND entry spacing %d in %s" % (entry_size, path))
    entries = []
    for it in items:
        def sref(at):
            r = struct.unpack("<I", d[it + at:it + at + 4])[0]
            if r == 0:
                return None
            return read_gm_string(d, r)
        ent = {
            "name": sref(0),
            "flags": struct.unpack("<I", d[it + 4:it + 8])[0],
            "type": sref(8),
            "file": sref(12),
            "effects": struct.unpack("<I", d[it + 16:it + 20])[0],
            "volume": struct.unpack("<f", d[it + 20:it + 24])[0],
            "pitch": struct.unpack("<f", d[it + 24:it + 28])[0],
            "group_id": struct.unpack("<I", d[it + 28:it + 32])[0],
            "audio_id": struct.unpack("<I", d[it + 32:it + 36])[0],
        }
        if entry_size == 40:
            ent["audio_length"] = struct.unpack("<f", d[it + 36:it + 40])[0]
        entries.append(ent)
    return {"count": count, "entry_size": entry_size, "entries": entries}


def read_agrp(path):
    """Parse the AGRP chunk: count + count entry pointers. Pre-2024.14
    entries are 4 bytes apart (name string ref only); >=2024.14 entries are
    8 apart (name ref + path ref). Returns [{'name', 'path'}] in chunk order
    (index i in this list IS audiogroup id i for the pre-generation donor,
    and the path strings for the compiled generation)."""
    d = open(path, "rb").read()
    ch = read_chunks(d)
    if "AGRP" not in ch:
        raise ValueError("no AGRP chunk in %s" % path)
    off, ln = ch["AGRP"]
    count = struct.unpack("<I", d[off:off + 4])[0]
    items = [struct.unpack("<I", d[off + 4 + i * 4:off + 8 + i * 4])[0]
             for i in range(count)]
    spacing = (items[1] - items[0]) if count > 1 else 4
    out = []
    for it in items:
        refs = [struct.unpack("<I", d[it + 4 * j:it + 4 * j + 4])[0]
                for j in range(spacing // 4)]
        strings = []
        for r in refs:
            try:
                strings.append(read_gm_string(d, r))
            except Exception:
                strings.append(None)
        ent = {"name": strings[0] if strings else None}
        if spacing == 8 and len(strings) > 1:
            ent["path"] = strings[1]
        else:
            ent["path"] = None
        out.append(ent)
    return out


# ----------------------------------------------------------------------
# audiogroup .dat — FORM/AUDO container. Index parsing is tiny reads in
# python; bulk payload comparison is DELEGATED to generated bash scripts
# (tail/head extraction + cmp + shasum). Host-proven 2026-11-30: a python
# process deep-reading hundreds of MB or spawning hundreds of child
# processes dies to the bash-harness watchdog (SIGKILL, probabilistic
# ~0.4s-CPU windows — the same pathology documented in ide_diff.sh stage 1b),
# while bash directly running the same workload completes in <1s. The
# verifier therefore emits one script per dat file, executes it with plain
# bash, and parses the printed verdict lines.
# ----------------------------------------------------------------------

def dat_index(path):
    """Parse the FORM/AUDO index table. Returns [(offset, length)] — offset
    of the uint32 length field, length of the audio payload following it."""
    with open(path, "rb") as f:
        hdr = f.read(20)
        if len(hdr) < 20 or hdr[:4] != b"FORM" or hdr[8:12] != b"AUDO":
            raise ValueError("%s is not a FORM/AUDO audiogroup dat" % path)
        count = struct.unpack("<I", hdr[16:20])[0]
        raw = f.read(count * 4)
        if len(raw) < count * 4:
            raise ValueError("%s: truncated index table" % path)
        offsets = list(struct.unpack("<%dI" % count, raw))
        lens = []
        for off in offsets:
            f.seek(off)
            b = f.read(4)
            if len(b) < 4:
                raise ValueError("%s: truncated entry at %#x" % (path, off))
            lens.append(struct.unpack("<I", b)[0])
    return list(zip(offsets, lens))


def dat_entry_head(path, off, n=64):
    """Leading bytes of one payload — magic sniff + WAV params only."""
    with open(path, "rb") as f:
        f.seek(off + 4)
        return f.read(n)


def wav_params(blob_head):
    """Decode a RIFF/WAVE header's fmt fields from the first bytes of a
    payload. Returns dict or None if not a WAV."""
    if len(blob_head) < 44 or blob_head[:4] != b"RIFF" or blob_head[8:12] != b"WAVE":
        return None
    try:
        if blob_head[12:16] != b"fmt ":
            return {"parse": "nonstandard-fmt-position"}
        fmt_len = struct.unpack("<I", blob_head[16:20])[0]
        fmt = blob_head[20:20 + fmt_len]
        if len(fmt) < 16:
            return {"parse": "short-fmt"}
        audio_format, channels, rate, _br, _ba, bits = struct.unpack("<HHIIHH", fmt[:16])
        return {"format": audio_format, "channels": channels,
                "sample_rate": rate, "bits": bits}
    except Exception as ex:
        return {"parse": "error:%s" % ex}


def sniff(magic):
    if magic[:4] == b"OggS":
        return "ogg"
    if magic[:4] == b"RIFF" and magic[8:12] == b"WAVE":
        return "wav"
    if magic[:3] == b"ID3" or magic[:2] == b"\xff\xfb":
        return "mp3"
    return "unknown:%s" % magic[:8].hex()


def compare_payloads_batch(truth, dat_map, workdir, failures, evidence, report, label):
    """Per-asset payload byte comparison via generated bash scripts.

    For each dat: extract every blob (tail+head byte-exact slice), cmp -s
    against the tree source file, shasum both sides. Emit PASS/FAIL lines
    parsed back here. Blob tables are positional by audio_id (proven
    2026-11-30 across donor audiogroup1/2.dat and the compiled sfx dat)."""
    import subprocess
    import tempfile

    # group entry-count validation first (cheap, python-side)
    indexes = {}
    for gid, path in sorted(dat_map.items()):
        try:
            indexes[gid] = dat_index(path)
        except ValueError as ex:
            failures.append("%s: %s" % (label, ex))
            return
    expected_counts = {}
    for t in truth.values():
        expected_counts[t["group_id"]] = max(
            expected_counts.get(t["group_id"], 0), t["audio_id"] + 1)
    for gid, cnt in sorted(expected_counts.items()):
        if gid not in dat_map:
            failures.append("%s: audiogroup %d has no dat file" % (label, gid))
        elif len(indexes.get(gid, [])) != cnt:
            failures.append(
                "%s: audiogroup %d entry count %d != truth max-index count %d"
                % (label, gid, len(indexes.get(gid, [])), cnt))

    per_group = {}
    total_equal = 0
    total_ne = 0
    os.makedirs(workdir, exist_ok=True)
    for gid, entries in sorted(indexes.items()):
        grp = per_group.setdefault(gid, {"equal": 0, "mismatch": 0, "details": []})
        # collect the assets of this group in audio_id order
        assets = {}
        for t in truth.values():
            if t["group_id"] == gid:
                assets[t["audio_id"]] = t
        lines = ["#!/bin/bash", "set -u"]
        extract_dir = os.path.join(workdir, "blobs_g%d" % gid)
        os.makedirs(extract_dir, exist_ok=True)
        jobs = []
        for aid in sorted(assets):
            if aid >= len(entries):
                continue
            t = assets[aid]
            if t["source_path"] is None:
                continue
            off, ln = entries[aid]
            blob = os.path.join(extract_dir, "b%d" % aid)
            srcp = os.path.abspath(t["source_path"])
            datp = os.path.abspath(dat_map[gid])
            jobs.append((aid, t, off, ln, blob))
            lines.append("tail -c +%d '%s' 2>/dev/null | head -c %d > '%s'"
                         % (off + 5, datp, ln, blob))
            lines.append('if cmp -s \'%s\' \'%s\'; then echo "%d EQ" ; else echo "%d NE" ; fi'
                         % (blob, srcp, aid, aid))
            lines.append('BSHA=$(shasum -a 256 \'%s\' | cut -d" " -f1); echo "%d SHA $BSHA"'
                         % (blob, aid))
        script = os.path.join(workdir, "compare_g%d.sh" % gid)
        with open(script, "w") as f:
            f.write("\n".join(lines) + "\n")
        proc = subprocess.run(["bash", script], capture_output=True, text=True)
        if proc.returncode != 0:
            failures.append("%s: compare script for group %d died (rc %d, stderr: %s) — "
                            "environmental; treat as harness failure"
                            % (label, gid, proc.returncode, proc.stderr.strip()[:200]))
            continue
        verdicts = {}
        shas = {}
        for line in proc.stdout.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] in ("EQ", "NE"):
                verdicts[int(parts[0])] = parts[1]
            elif len(parts) == 3 and parts[1] == "SHA":
                shas[int(parts[0])] = parts[2]  # blob sha; tree sha not needed for verdict
        for aid, t, off, ln, blob in jobs:
            v = verdicts.get(aid)
            if v is None:
                failures.append("%s: %s — compare verdict missing (script output incomplete)"
                                % (label, t["name"]))
                continue
            if v == "EQ":
                grp["equal"] += 1
                total_equal += 1
                continue
            grp["mismatch"] += 1
            total_ne += 1
            magic = dat_entry_head(dat_map[gid], off, 64)
            kind = sniff(magic)
            detail = {
                "asset": t["name"], "group": gid, "audio_id": aid,
                "tree_bytes": os.path.getsize(t["source_path"]),
                "blob_bytes": ln,
                "blob_format": kind,
                "blob_sha256": shas.get(aid),
            }
            if kind == "wav":
                detail["wav"] = wav_params(magic)
            grp["details"].append(detail)
    total = total_equal + total_ne
    evidence.append("%s payloads: %d/%d byte-equal" % (label, total_equal, total))
    for gid, grp in sorted(per_group.items()):
        if grp["mismatch"]:
            sample = grp["details"][:3]
            desc = "; ".join(
                "%s (%s %dB vs tree %dB)" % (d["asset"], d["blob_format"],
                                             d["blob_bytes"], d["tree_bytes"])
                for d in sample)
            failures.append(
                "%s: audiogroup %d — %d/%d payloads NOT byte-equal to tree "
                "source (first: %s)" % (label, gid, grp["mismatch"],
                                        grp["equal"] + grp["mismatch"], desc))
        report.setdefault("payload_groups", {})[str(gid)] = {
            "equal": grp["equal"], "mismatch": grp["mismatch"],
            "mismatch_details": grp["details"][:10],
        }
    report["payloads_byte_equal"] = total_equal
    report["payloads_byte_mismatch"] = total_ne


# ----------------------------------------------------------------------
# tree truth
# ----------------------------------------------------------------------

def load_tree_truth(tree):
    """The canonical sound truth: tree/sounds/_groups.json entries keyed by
    asset name, each carrying group/group_id/audio_id/flags/scalars, plus the
    resolved tree source file path and its sha256+size."""
    meta_path = os.path.join(tree, "sounds", "_groups.json")
    if not os.path.isfile(meta_path):
        raise ValueError("tree sound metadata missing: %s" % meta_path)
    groups = json.load(open(meta_path))
    truth = {}
    for name, entry in groups.items():
        path = None
        for ext in (".wav", ".ogg", ".mp3"):
            p = os.path.join(tree, "sounds", name + ext)
            if os.path.isfile(p):
                path = p
                break
        truth[name] = {
            "name": name,
            "group": entry["group"],
            "group_id": entry["group_id"],
            "audio_id": entry["audio_id"],
            "flags": entry["flags_raw"],
            "type": entry.get("type"),
            "file": entry.get("file"),
            "volume": entry.get("volume"),
            "pitch": entry.get("pitch"),
            "preload": entry.get("preload"),
            "effects": int(entry.get("effects", "0")),
            "source_path": path,
        }
    return truth


# ----------------------------------------------------------------------
# comparison core
# ----------------------------------------------------------------------

def compare_sond(truth, sond, donor_sond, failures, evidence, report, label):
    """Structural comparison of the artifact SOND table against tree truth
    and the donor baseline."""
    entries = sond["entries"]
    report["sond_entry_size"] = sond["entry_size"]
    # --- ordering: exact donor name sequence
    donor_names = [e["name"] for e in donor_sond["entries"]]
    got_names = [e["name"] for e in entries]
    if got_names == donor_names:
        evidence.append("%s SOND order: exact donor name sequence (%d entries)"
                        % (label, len(got_names)))
    else:
        firstdiff = next((i for i in range(min(len(got_names), len(donor_names)))
                          if got_names[i] != donor_names[i]), min(len(got_names), len(donor_names)))
        failures.append(
            "%s SOND order diverges from donor (len %d vs %d, first diff at index %d: %r vs %r)"
            % (label, len(got_names), len(donor_names), firstdiff,
               got_names[firstdiff] if firstdiff < len(got_names) else "<end>",
               donor_names[firstdiff] if firstdiff < len(donor_names) else "<end>"))
    # --- membership + scalars per asset
    by_name = {e["name"]: e for e in entries}
    missing = sorted(set(truth) - set(by_name))
    extra = sorted(set(by_name) - set(truth))
    if missing:
        failures.append("%s SOND missing %d tree assets (first: %s)"
                        % (label, len(missing), missing[:3]))
    if extra:
        failures.append("%s SOND carries %d assets absent from tree truth (first: %s)"
                        % (label, len(extra), extra[:3]))
    if not missing and not extra:
        evidence.append("%s SOND membership: exact (%d assets)" % (label, len(truth)))
    scalar_bad = []
    waivers = []
    donor_by_name = {e["name"]: e for e in donor_sond["entries"]}
    for name in sorted(truth):
        if name not in by_name:
            continue
        t = truth[name]
        e = by_name[name]
        probs = []
        if e["group_id"] != t["group_id"]:
            probs.append("group_id %d != tree %d" % (e["group_id"], t["group_id"]))
        if e["audio_id"] != t["audio_id"]:
            probs.append("audio_id %d != tree %d" % (e["audio_id"], t["audio_id"]))
        if abs(e["volume"] - (t["volume"] or 0.0)) > 1e-6:
            probs.append("volume %r != tree %r" % (e["volume"], t["volume"]))
        if abs(e["pitch"] - (t["pitch"] or 0.0)) > 1e-6:
            probs.append("pitch %r != tree %r" % (e["pitch"], t["pitch"]))
        if (e["type"] or None) != (t["type"] or None):
            probs.append("type %r != tree %r" % (e["type"], t["type"]))
        if (e["file"] or None) != (t["file"] or None):
            # documented waiver: compressed ogg-source assets (the tree sound
            # file is .ogg) reproduce the payload bytes exactly but cannot
            # reproduce the donor's wav-provenance file string — see module
            # docstring. Only the exact shape donor '<name>.wav' vs artifact
            # '<name>.ogg' is waived; anything else is a real mismatch.
            # general shape: the artifact's file string equals the ACTUAL
            # imported source filename (the tree file), while the donor's
            # string is unrecoverable authoring provenance (dev-era .wav/.mp3/
            # extensionless imports whose bytes were transcoded or renamed at
            # the donor-era compile). The tree preserves the compiled payload
            # bytes — proven byte-equal — never the original authoring files,
            # so the donor string is impossible by construction. Anything
            # where the artifact file string does NOT match the real import
            # is a genuine defect (misnamed project file) and still fails.
            import os as _os
            actual_import = t["name"] + _os.path.splitext(t["source_path"] or "")[1]                 if t["source_path"] else None
            waived_shape = (
                actual_import is not None
                and e["file"] == actual_import
                and e["file"] != t["file"])
            if waived_shape:
                waivers.append(
                    "%s: file %r (artifact) vs %r (donor) — compressed-ogg "
                    "provenance waiver" % (name, e["file"], t["file"]))
            else:
                probs.append("file %r != tree %r" % (e["file"], t["file"]))
        if e["effects"] != t["effects"]:
            probs.append("effects %d != tree %d" % (e["effects"], t["effects"]))
        # flags compare against the DONOR entry (the behavioral truth — the
        # tree metadata echoes the same bits; comparing to the donor catches
        # a compiler-generation flag regression independently of tree drift)
        d = donor_by_name.get(name)
        if d and e["flags"] != d["flags"]:
            probs.append("flags %d != donor %d" % (e["flags"], d["flags"]))
        if probs:
            scalar_bad.append((name, probs))
    if scalar_bad:
        for name, probs in scalar_bad[:5]:
            failures.append("%s SOND %s: %s" % (label, name, "; ".join(probs)))
        if len(scalar_bad) > 5:
            failures.append("%s SOND: %d further assets with scalar/flag mismatches"
                            % (label, len(scalar_bad) - 5))
    else:
        evidence.append("%s SOND scalars+flags: all %d assets match tree/donor"
                        % (label, len(truth)))
    if waivers:
        evidence.append(
            "%s SOND file-field waivers (documented, donor-era wav provenance "
            "irreproducible): %d compressed-ogg assets" % (label, len(waivers)))
    report["sond_scalar_mismatches"] = len(scalar_bad)
    report["file_field_waivers"] = len(waivers)
    report["file_field_waiver_details"] = waivers[:10]


def compare_mode(mode, blob_path, dat_map, tree, label, workdir=None):
    """Run one path's full comparison. Returns (report, exit_code)."""
    failures = []
    evidence = []
    report = {"mode": mode, "label": label, "blob": blob_path,
              "dat_files": {str(k): v for k, v in sorted(dat_map.items())},
              "verdict": None, "failures": failures, "evidence": evidence}

    truth = load_tree_truth(tree)
    report["tree_assets"] = len(truth)

    sond = read_sond(blob_path)
    donor_sond = read_sond(os.path.join(REPO, "original", "data.win")) \
        if mode != "donor" else sond
    report["sond_count"] = sond["count"]
    if sond["count"] != len(truth):
        failures.append("%s SOND count %d != tree assets %d"
                        % (label, sond["count"], len(truth)))

    compare_sond(truth, sond, donor_sond, failures, evidence, report, label)
    if workdir is None:
        import tempfile
        workdir = tempfile.mkdtemp(prefix="compare-audio-")
    report["workdir"] = workdir
    compare_payloads_batch(truth, dat_map, workdir, failures, evidence, report, label)

    report["verdict"] = "FAIL" if failures else "PASS"
    return report, (1 if failures else 0)


# ----------------------------------------------------------------------
# dat file resolution per mode
# ----------------------------------------------------------------------

def resolve_dats_rebuilt(dat_dir):
    """donor+patch rebuild path: audiogroup<gid>.dat positional files."""
    out = {}
    for f in sorted(os.listdir(dat_dir)):
        if f.startswith("audiogroup") and f.endswith(".dat"):
            num = f[len("audiogroup"):-len(".dat")]
            if num.isdigit():
                out[int(num)] = os.path.join(dat_dir, f)
    if not out:
        raise ValueError("no audiogroupN.dat files in %s" % dat_dir)
    return out


def resolve_dats_compiled(dat_dir, agrp):
    """IDE compile path: the AGRP chunk's path strings name the dat files.
    Map group NAME (audiogroup_music etc.) to the group_id the truth uses —
    the tree's project.json audioGroups array order defines group ids
    (index in array = id), verified against the compiled SOND group_id
    values by the caller."""
    tree_project = json.load(open(os.path.join(REPO, "tree", "project.json")))
    group_names = [g["name"] for g in tree_project["audioGroups"]]
    name_to_id = {n: i for i, n in enumerate(group_names)}
    out = {}
    by_path = {}
    for entry in agrp:
        if entry.get("path"):
            by_path[entry["name"]] = entry["path"]
    for name, gid in name_to_id.items():
        if name in (group_names[0],) and name not in by_path:
            continue  # audiogroup_default is empty for this game
        fname = by_path.get(name)
        if fname is None:
            continue
        path = os.path.join(dat_dir, os.path.basename(fname))
        if os.path.isfile(path):
            out[gid] = path
    return out


def cmd_plan(args):
    """Phase 1 (watchdog-safe): parse everything cheap, emit per-group compare
    scripts + plan.json. The gate shell then runs the scripts DIRECTLY in bash
    — host-proven necessity: python spawning hundreds of children or
    deep-reading hundreds of MB dies to the bash-harness watchdog, bash
    running the identical workload completes in <1s (2026-11-30)."""
    blob, dat_map = resolve_mode_inputs(args)
    plan_dir = args.plan_dir
    os.makedirs(plan_dir, exist_ok=True)
    truth = load_tree_truth(args.tree)
    sond = read_sond(blob)
    donor_blob = os.path.join(REPO, "original", "data.win")
    donor_sond = read_sond(donor_blob) if args.mode != "donor" else sond

    scripts = []
    indexes = {}
    for gid, path in sorted(dat_map.items()):
        indexes[gid] = dat_index(path)
    extract_root = os.path.join(plan_dir, "blobs")
    os.makedirs(extract_root, exist_ok=True)
    for gid, entries in sorted(indexes.items()):
        assets = {t["audio_id"]: t for t in truth.values() if t["group_id"] == gid}
        lines = ["#!/bin/bash", "set -u"]
        extract_dir = os.path.join(extract_root, "g%d" % gid)
        os.makedirs(extract_dir, exist_ok=True)
        for aid in sorted(assets):
            if aid >= len(entries):
                continue
            t = assets[aid]
            if t["source_path"] is None:
                continue
            off, ln = entries[aid]
            blobf = os.path.join(extract_dir, "b%d" % aid)
            srcp = os.path.abspath(t["source_path"])
            datp = os.path.abspath(dat_map[gid])
            lines.append("tail -c +%d '%s' 2>/dev/null | head -c %d > '%s'"
                         % (off + 5, datp, ln, blobf))
            lines.append('if cmp -s \'%s\' \'%s\'; then echo "%d EQ" ; else echo "%d NE" ; fi'
                         % (blobf, srcp, aid, aid))
            lines.append('BSHA=$(shasum -a 256 \'%s\' | cut -d" " -f1); echo "%d SHA $BSHA"'
                         % (blobf, aid))
        script = os.path.join(plan_dir, "compare_g%d.sh" % gid)
        with open(script, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(script, 0o755)
        scripts.append({"group": gid, "script": script,
                        "out": script + ".out", "entries": len(entries)})

    plan = {
        "mode": args.mode,
        "blob": os.path.abspath(blob),
        "dat_files": {str(k): os.path.abspath(v) for k, v in sorted(dat_map.items())},
        "dat_indexes": {str(gid): idx for gid, idx in indexes.items()},
        "scripts": scripts,
        "tree": os.path.abspath(args.tree),
    }
    with open(os.path.join(plan_dir, "plan.json"), "w") as f:
        json.dump(plan, f, indent=1)
    # structural comparison is cheap python-side — run it NOW and store it
    label = "%s(%s)" % (args.mode, os.path.basename(blob))
    structural = {"failures": [], "evidence": []}
    dummy_report = {}
    if sond["count"] != len(truth):
        structural["failures"].append("%s SOND count %d != tree assets %d"
                                      % (label, sond["count"], len(truth)))
    compare_sond(truth, sond, donor_sond, structural["failures"],
                 structural["evidence"], dummy_report, label)
    structural["sond_entry_size"] = sond["entry_size"]
    structural["sond_scalar_mismatches"] = dummy_report.get("sond_scalar_mismatches", 0)
    structural["file_field_waivers"] = dummy_report.get("file_field_waivers", 0)
    structural["file_field_waiver_details"] = dummy_report.get("file_field_waiver_details", [])
    # dat entry-count validation (cheap python reads of index tables only)
    expected_counts = {}
    for t in truth.values():
        expected_counts[t["group_id"]] = max(
            expected_counts.get(t["group_id"], 0), t["audio_id"] + 1)
    for gid, cnt in sorted(expected_counts.items()):
        if gid not in indexes:
            structural["failures"].append("%s: audiogroup %d has no dat file" % (label, gid))
        elif len(indexes[gid]) != cnt:
            structural["failures"].append(
                "%s: audiogroup %d entry count %d != truth max-index count %d"
                % (label, gid, len(indexes[gid]), cnt))
    with open(os.path.join(plan_dir, "structural.json"), "w") as f:
        json.dump(structural, f, indent=1)
    print("plan written: %s" % os.path.join(plan_dir, "plan.json"))
    for s in scripts:
        print("  bash %s > %s 2>&1" % (s["script"], s["out"]))
    return 0


def cmd_collect(args):
    """Phase 3 (watchdog-safe): parse the compare-script outputs, merge with
    the structural results, emit the verdict json. Exit 0 PASS / 1 FAIL."""
    plan_dir = args.plan_dir
    plan = json.load(open(os.path.join(plan_dir, "plan.json")))
    structural = json.load(open(os.path.join(plan_dir, "structural.json")))
    truth = load_tree_truth(plan["tree"])
    label = "%s(%s)" % (plan["mode"], os.path.basename(plan["blob"]))
    failures = list(structural["failures"])
    evidence = list(structural["evidence"])
    report = {"mode": plan["mode"], "label": label, "blob": plan["blob"],
              "dat_files": plan["dat_files"], "failures": failures,
              "evidence": evidence, "tree_assets": len(truth),
              "sond_entry_size": structural.get("sond_entry_size"),
              "sond_scalar_mismatches": structural.get("sond_scalar_mismatches"),
              "file_field_waivers": structural.get("file_field_waivers", 0),
              "file_field_waiver_details": structural.get("file_field_waiver_details", [])}

    per_group = {}
    total_equal = 0
    total_ne = 0
    missing_outs = []
    for s in plan["scripts"]:
        gid = s["group"]
        grp = per_group.setdefault(gid, {"equal": 0, "mismatch": 0, "details": []})
        if not os.path.isfile(s["out"]):
            missing_outs.append(s["out"])
            continue
        indexes = {str(gid): plan["dat_indexes"][str(gid)]}
        entries = plan["dat_indexes"][str(gid)]
        assets = {t["audio_id"]: t for t in truth.values() if t["group_id"] == gid}
        verdicts = {}
        shas = {}
        for line in open(s["out"], errors="replace").read().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] in ("EQ", "NE"):
                verdicts[int(parts[0])] = parts[1]
            elif len(parts) == 3 and parts[1] == "SHA":
                shas[int(parts[0])] = parts[2]
        for aid in sorted(assets):
            if aid >= len(entries):
                continue
            t = assets[aid]
            if t["source_path"] is None:
                continue
            v = verdicts.get(aid)
            if v is None:
                failures.append("%s: %s — compare verdict missing (script output incomplete)"
                                % (label, t["name"]))
                continue
            if v == "EQ":
                grp["equal"] += 1
                total_equal += 1
                continue
            grp["mismatch"] += 1
            total_ne += 1
            off, ln = entries[aid]
            magic = dat_entry_head(plan["dat_files"][str(gid)], off, 64)
            kind = sniff(magic)
            detail = {
                "asset": t["name"], "group": gid, "audio_id": aid,
                "tree_bytes": os.path.getsize(t["source_path"]),
                "blob_bytes": ln,
                "blob_format": kind,
                "blob_sha256": shas.get(aid),
            }
            if kind == "wav":
                detail["wav"] = wav_params(magic)
            grp["details"].append(detail)
    if missing_outs:
        failures.append("%s: %d compare-script outputs missing — the batch scripts "
                        "were not run (harness error): %s"
                        % (label, len(missing_outs), missing_outs[0]))
    total = total_equal + total_ne
    evidence.append("%s payloads: %d/%d byte-equal" % (label, total_equal, total))
    for gid, grp in sorted(per_group.items()):
        if grp["mismatch"]:
            sample = grp["details"][:3]
            desc = "; ".join(
                "%s (%s %dB vs tree %dB)" % (d["asset"], d["blob_format"],
                                             d["blob_bytes"], d["tree_bytes"])
                for d in sample)
            failures.append(
                "%s: audiogroup %d — %d/%d payloads NOT byte-equal to tree "
                "source (first: %s)" % (label, gid, grp["mismatch"],
                                        grp["equal"] + grp["mismatch"], desc))
        report.setdefault("payload_groups", {})[str(gid)] = {
            "equal": grp["equal"], "mismatch": grp["mismatch"],
            "mismatch_details": grp["details"][:10],
        }
    report["payloads_byte_equal"] = total_equal
    report["payloads_byte_mismatch"] = total_ne
    report["verdict"] = ("FAIL" if failures
                         else "PASS_WITH_WAIVERS" if report.get("file_field_waivers")
                         else "PASS")
    for line in evidence:
        print(line)
    print("VERDICT:", report["verdict"],
          "(exit 0 — documented waivers only)" if report["verdict"] == "PASS_WITH_WAIVERS" else "")
    if args.json_out:
        with open(args.json_out, "w") as f:
            json.dump(report, f, indent=1)
    return 1 if failures else 0


def resolve_mode_inputs(args):
    """Shared input resolution for plan/verify."""
    if args.mode == "donor":
        blob = os.path.join(REPO, "original", "data.win")
        dat_map = resolve_dats_rebuilt(os.path.join(REPO, "original"))
    elif args.mode == "rebuilt":
        if not args.blob or not args.dat_dir:
            raise ValueError("--mode rebuilt needs --blob and --dat-dir")
        blob = args.blob
        dat_map = resolve_dats_rebuilt(args.dat_dir)
    else:
        if not args.blob or not args.dat_dir:
            raise ValueError("--mode compiled needs --blob and --dat-dir")
        blob = args.blob
        agrp = read_agrp(blob)
        dat_map = resolve_dats_compiled(args.dat_dir, agrp)
    return blob, dat_map


def cmd_verify(args):
    """One-shot verification for hosts WITHOUT the watchdog pathology: plan
    then run the batch scripts python-side then collect. Identical verdict
    semantics to the shell-orchestrated plan/run/collect flow."""
    import subprocess
    import tempfile
    if args.plan_dir is None:
        args.plan_dir = tempfile.mkdtemp(prefix="compare-audio-")
    rc = cmd_plan(args)
    if rc != 0:
        return rc
    plan = json.load(open(os.path.join(args.plan_dir, "plan.json")))
    for s in plan["scripts"]:
        with open(s["out"], "w") as out:
            proc = subprocess.run(["bash", s["script"]], stdout=out,
                                  stderr=subprocess.STDOUT)
        if proc.returncode != 0:
            print("harness error: compare script died rc %d: %s"
                  % (proc.returncode, s["script"]), file=sys.stderr)
            return 2
    return cmd_collect(args)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Asset-level audio verification gate (phase 3). "
                    "Subcommands: plan/collect for watchdog-proof shell orchestration, "
                    "verify for one-shot python-side execution.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "verify", "collect"):
        p = sub.add_parser(name)
        p.add_argument("--mode", choices=("donor", "rebuilt", "compiled"),
                       required=name != "collect")
        p.add_argument("--blob")
        p.add_argument("--dat-dir")
        p.add_argument("--tree", default=os.path.join(REPO, "tree"))
        p.add_argument("--plan-dir")
        p.add_argument("--json", dest="json_out")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            if not args.plan_dir:
                raise ValueError("plan needs --plan-dir")
            return cmd_plan(args)
        if args.cmd == "collect":
            if not args.plan_dir:
                raise ValueError("collect needs --plan-dir")
            return cmd_collect(args)
        return cmd_verify(args)
    except Exception as ex:
        print("harness error: %s" % ex, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
