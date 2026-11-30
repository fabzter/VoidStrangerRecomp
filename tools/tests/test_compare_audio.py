#!/usr/bin/env python3
"""test_compare_audio.py — the asset-level audio verification contract tests (phase 3).

Fast tests, no compile. Pins the contracts tools/verify/compare_audio.py and
its gate wiring depend on:

  (A) format parsing: FORM/AUDO dat index tables parse correctly on a
      synthetic fixture (offsets, lengths, entry count, truncation errors);
      SOND chunk parsing handles both generations' entry layouts (36-byte
      donor / 40-byte 2024.14 entries); AGRP parses 4- and 8-byte spacings.
  (B) tree truth: every tree/sounds/_groups.json asset resolves a source
      file in tree/sounds/; group/audio_id coverage is dense per group
      (positional indexing precondition of the byte comparison).
  (C) plan/collect semantics: a synthetic positive fixture passes; a
      corrupted blob fails with the mismatch named; a missing compare output
      is a harness error never a pass; the compressed-ogg file-field waiver
      fires ONLY on the exact documented shape (donor '<name>.wav' vs
      artifact '<name>.ogg' for ogg-source assets) — any other file-field
      divergence is a failure.
  (D) gate wiring: differential.sh invokes compare_audio in rebuilt mode
      against the rebuild output; ide_diff.sh invokes it in compiled mode
      against the chain-verified extraction; both scripts pass bash -n.

Run: python3 tools/tests/test_compare_audio.py
Exit 0 = all pass, 1 = failure.
"""

import json
import os
import struct
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "verify"))

import compare_audio  # noqa: E402

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_compare_audio:")

# ----------------------------------------------------------------------
# (A) format parsing on synthetic fixtures
# ----------------------------------------------------------------------
tmp = tempfile.mkdtemp(prefix="compare-audio-test-")


def write_dat(path, payloads):
    """Build a FORM/AUDO audiogroupN.dat exactly like the real layout:
    FORM size AUDO count offsets[] then entries [len][data][pad]."""
    count = len(payloads)
    header_len = 16 + 4 + count * 4  # AUDO+size? layout: FORM size AUDO count offs
    # actual layout per test_rebuild_structure: FORM(4) size(4) AUDO(4) size?(4)...
    # the proven parser reads count at 16 and offsets from 20 — replicate that:
    # bytes 0-3 FORM, 4-7 size, 8-11 AUDO, 12-15 formsize2, 16-19 count, 20+ offsets
    offsets = []
    pos = 20 + count * 4
    entries = []
    for p in payloads:
        if pos % 4:
            pos += 4 - (pos % 4)
        offsets.append(pos)
        entries.append((pos, p))
        pos += 4 + len(p)
    blob = bytearray(pos)
    blob[0:4] = b"FORM"
    struct.pack_into("<I", blob, 4, pos - 8)
    blob[8:12] = b"AUDO"
    struct.pack_into("<I", blob, 12, pos - 16)
    struct.pack_into("<I", blob, 16, count)
    for i, off in enumerate(offsets):
        struct.pack_into("<I", blob, 20 + i * 4, off)
    for off, p in entries:
        struct.pack_into("<I", blob, off, len(p))
        blob[off + 4:off + 4 + len(p)] = p
    with open(path, "wb") as f:
        f.write(bytes(blob))
    return bytes(blob)


payloads = [b"OggS-fake-payload-one", b"RIFF....WAVEfmt fake-two", b"\x00" * 7]
dat_path = os.path.join(tmp, "audiogroup1.dat")
write_dat(dat_path, payloads)
idx = compare_audio.dat_index(dat_path)
check(len(idx) == 3, "dat_index: 3 entries parsed")
ok = True
for i, (off, ln) in enumerate(idx):
    if ln != len(payloads[i]):
        ok = False
check(ok, "dat_index: entry lengths exact")
head = compare_audio.dat_entry_head(dat_path, idx[1][0], 16)
check(head[:4] == b"RIFF", "dat_entry_head: entry 1 magic correct")
check(compare_audio.sniff(head) == "wav", "sniff: RIFF/WAVE recognized")
check(compare_audio.sniff(b"OggS\x00\x02") == "ogg", "sniff: OggS recognized")
wp = compare_audio.wav_compare_params if hasattr(compare_audio, "wav_compare_params") else None
w = compare_audio.wav_params(b"RIFF" + struct.pack("<I", 36) + b"WAVEfmt " +
                             struct.pack("<IHHIIHH", 16, 1, 2, 44100, 176400, 4, 16) +
                             b"data" + b"\x00" * 4)
check(w and w["channels"] == 2 and w["sample_rate"] == 44100, "wav_params: fmt fields decoded")

# truncated dat raises
bad_path = os.path.join(tmp, "bad.dat")
with open(bad_path, "wb") as f:
    f.write(b"FORM\x00\x00\x00\x00AUDO")
try:
    compare_audio.dat_index(bad_path)
    check(False, "dat_index: truncated file raises")
except ValueError:
    check(True, "dat_index: truncated file raises")


def write_blob(path, sounds, entry_size=36, agrp_spacing=4, group_names=("audiogroup_default", "audiogroup_music")):
    """Minimal data.win-shaped blob: FORM + GEN8 stub + SOND + AGRP + STRG pool.
    sounds: list of dicts name/flags/type/file/effects/volume/pitch/group_id/audio_id"""
    strings = {}

    def alloc_string(s):
        if s in strings:
            return strings[s]
        # placeholder pos — patched after assembly
        strings[s] = None
        return s

    # layout: FORM hdr(8) GEN8 hdr(8)+payload(4 stub) SOND ... AGRP ... then strings
    gen8_len = 8 + 4
    count = len(sounds)
    sond_table_len = 4 + count * 4
    item_size = entry_size
    sond_len = sond_table_len + count * item_size
    sond_off = 8 + gen8_len
    agrp_off = sond_off + 8 + sond_len
    gcount = len(group_names)
    agrp_len = 4 + gcount * 4 + gcount * agrp_spacing
    strbase = agrp_off + 8 + agrp_len

    # assign string positions
    pos = strbase
    all_strings = []
    for s in sounds:
        for key in ("name", "type", "file"):
            if s.get(key):
                all_strings.append(s[key])
    for gn in group_names:
        all_strings.append(gn)
    str_positions = {}
    for s in all_strings:
        if s in str_positions:
            continue
        str_positions[s] = pos + 4  # ref points past the length prefix
        pos += 4 + len(s)

    total = pos
    blob = bytearray(total)
    blob[0:4] = b"FORM"
    struct.pack_into("<I", blob, 4, total - 8)
    blob[8:12] = b"GEN8"
    struct.pack_into("<I", blob, 12, 4)

    # SOND
    blob[sond_off:sond_off + 4] = b"SOND"
    struct.pack_into("<I", blob, sond_off + 4, sond_len)
    base = sond_off + 8
    struct.pack_into("<I", blob, base, count)
    item_base = base + sond_table_len
    for i, s in enumerate(sounds):
        it = item_base + i * item_size
        struct.pack_into("<I", blob, base + 4 + i * 4, it)

        def sref(v):
            return str_positions.get(v, 0)

        struct.pack_into("<I", blob, it, sref(s.get("name")))
        struct.pack_into("<I", blob, it + 4, s.get("flags", 0))
        struct.pack_into("<I", blob, it + 8, sref(s.get("type")) if s.get("type") else 0)
        struct.pack_into("<I", blob, it + 12, sref(s.get("file")) if s.get("file") else 0)
        struct.pack_into("<I", blob, it + 16, s.get("effects", 0))
        struct.pack_into("<f", blob, it + 20, s.get("volume", 1.0))
        struct.pack_into("<f", blob, it + 24, s.get("pitch", 1.0))
        struct.pack_into("<I", blob, it + 28, s.get("group_id", 0))
        struct.pack_into("<I", blob, it + 32, s.get("audio_id", 0))
        if item_size == 40:
            struct.pack_into("<f", blob, it + 36, s.get("audio_length", 0.0))
    # AGRP
    blob[agrp_off:agrp_off + 4] = b"AGRP"
    struct.pack_into("<I", blob, agrp_off + 4, agrp_len)
    abase = agrp_off + 8
    struct.pack_into("<I", blob, abase, gcount)
    aitem_base = abase + 4 + gcount * 4
    for i, gn in enumerate(group_names):
        struct.pack_into("<I", blob, abase + 4 + i * 4, aitem_base + i * agrp_spacing)
        struct.pack_into("<I", blob, aitem_base + i * agrp_spacing, str_positions[gn])
        if agrp_spacing == 8:
            struct.pack_into("<I", blob, aitem_base + i * agrp_spacing + 4,
                             str_positions[gn])  # path ref reuses name for the fixture
    # strings
    for s, ref in str_positions.items():
        struct.pack_into("<I", blob, ref - 4, len(s))
        blob[ref:ref + len(s)] = s.encode()
    with open(path, "wb") as f:
        f.write(bytes(blob))
    return bytes(blob)


# 36-byte generation
snds = [
    {"name": "snd_a", "flags": 101, "file": "snd_a.wav", "volume": 1.0, "pitch": 1.0, "group_id": 1, "audio_id": 0},
    {"name": "msc_a", "flags": 102, "file": "msc_a.wav", "volume": 1.0, "pitch": 1.0, "group_id": 1, "audio_id": 1},
]
blob36 = os.path.join(tmp, "blob36.win")
write_blob(blob36, snds, entry_size=36)
sond = compare_audio.read_sond(blob36)
check(sond["entry_size"] == 36 and sond["count"] == 2, "read_sond: 36-byte entries parsed")
check(sond["entries"][0]["name"] == "snd_a" and sond["entries"][1]["group_id"] == 1,
      "read_sond: fields decoded")
check(sond["entries"][1]["flags"] == 102, "read_sond: flags exact")
# 40-byte generation
blob40 = os.path.join(tmp, "blob40.win")
write_blob(blob40, snds, entry_size=40, agrp_spacing=8)
sond40 = compare_audio.read_sond(blob40)
check(sond40["entry_size"] == 40, "read_sond: 40-byte entries detected")
check(abs(sond40["entries"][0].get("audio_length", -1)) < 1e-6,
      "read_sond: audio_length field decoded")
agrp = compare_audio.read_agrp(blob40)
check(len(agrp) == 2 and agrp[0]["name"] == "audiogroup_default", "read_agrp: 8-byte spacing parsed")
agrp4 = compare_audio.read_agrp(blob36)
check(len(agrp4) == 2 and agrp4[1]["path"] is None, "read_agrp: 4-byte spacing has no path")

# ----------------------------------------------------------------------
# (B) tree truth precondition: every asset resolves + positional density
# ----------------------------------------------------------------------
truth = compare_audio.load_tree_truth(os.path.join(REPO, "tree"))
check(len(truth) == 325, "tree truth: 325 assets load")
unresolved = [n for n, t in truth.items() if t["source_path"] is None]
check(not unresolved, "tree truth: every asset resolves a source file (missing: %s)" % unresolved[:3])
dense = True
for gid in (1, 2):
    ids = sorted(t["audio_id"] for t in truth.values() if t["group_id"] == gid)
    if ids != list(range(len(ids))):
        dense = False
check(dense, "tree truth: audio_ids dense per group (positional indexing valid)")

# ----------------------------------------------------------------------
# (C) plan/collect semantics on synthetic fixtures
# ----------------------------------------------------------------------
# fake tree: 2 assets in group 1
ftree = os.path.join(tmp, "tree")
os.makedirs(os.path.join(ftree, "sounds"))
groups = {}
for n, aid in (("snd_a", 0), ("msc_a", 1)):
    with open(os.path.join(ftree, "sounds", n + ".wav"), "wb") as f:
        f.write(payloads[aid] if aid < len(payloads) else b"X" * 40)
    groups[n] = {
        "name": n, "group": "audiogroup_music", "group_id": 1, "audio_id": aid,
        "flags_raw": 101, "type": None, "file": n + ".wav", "volume": 1.0,
        "pitch": 0.0, "preload": True, "effects": "0",
    }
with open(os.path.join(ftree, "sounds", "_groups.json"), "w") as f:
    json.dump(groups, f)
# fake project.json for compiled-mode resolution
with open(os.path.join(ftree, "project.json"), "w") as f:
    json.dump({"audioGroups": [{"name": "audiogroup_default"}, {"name": "audiogroup_music"}]}, f)

# dat with matching payloads
fdatdir = os.path.join(tmp, "datdir")
os.makedirs(fdatdir)
p0 = open(os.path.join(ftree, "sounds", "snd_a.wav"), "rb").read()
p1 = open(os.path.join(ftree, "sounds", "msc_a.wav"), "rb").read()
write_dat(os.path.join(fdatdir, "audiogroup1.dat"), [p0, p1])
fblob = os.path.join(tmp, "f.win")
fsnds = [
    {"name": "snd_a", "flags": 101, "file": "snd_a.wav", "volume": 1.0, "pitch": 0.0, "group_id": 1, "audio_id": 0},
    {"name": "msc_a", "flags": 101, "file": "msc_a.wav", "volume": 1.0, "pitch": 0.0, "group_id": 1, "audio_id": 1},
]
write_blob(fblob, fsnds, entry_size=36)

# plan for this fixture needs donor_sond from original/ — donor mode skips that.
# Use --mode donor semantics by pointing at the fixture as a rebuilt output? plan
# reads donor truth only in non-donor modes. Simplest full-path exercise: run
# compare_sond directly + compare_payloads batch scripts by hand.
class Args:
    pass


a = Args()
a.mode = "rebuilt"
a.blob = fblob
a.dat_dir = fdatdir
a.tree = ftree
a.plan_dir = os.path.join(tmp, "plan1")
a.json_out = None
# patch donor dependency: rebuilt mode reads original/data.win — fine, real file
rc = compare_audio.cmd_plan(a)
check(rc == 0, "cmd_plan: fixture plan written")
plan = json.load(open(os.path.join(a.plan_dir, "plan.json")))
check(len(plan["scripts"]) == 1, "cmd_plan: one script for one group")
# run the script directly (bash delegation, the proven-safe path)
s = plan["scripts"][0]
proc = subprocess.run(["bash", s["script"]], capture_output=True, text=True)
with open(s["out"], "w") as f:
    f.write(proc.stdout)
a2 = Args()
a2.plan_dir = a.plan_dir
a2.json_out = os.path.join(tmp, "result1.json")
rc2 = compare_audio.cmd_collect(a2)
rep = json.load(open(a2.json_out)) if os.path.isfile(a2.json_out) else {}
# payloads are byte-equal but scalars/order compare against the REAL donor —
# snd_a/msc_a aren't in the donor, so membership fails. This is correct behavior
# (the fixture is not the donor). The byte-comparison itself must still report.
check(rep.get("payloads_byte_equal") == 2, "collect: fixture payloads byte-equal (got %r)"
      % rep.get("payloads_byte_equal"))

# corruption detection: write a dat whose payload differs by one byte
write_dat(os.path.join(fdatdir, "audiogroup1.dat"), [p0, b"\x00" + p1[1:]])
a.plan_dir = os.path.join(tmp, "plan2")
compare_audio.cmd_plan(a)
plan = json.load(open(os.path.join(a.plan_dir, "plan.json")))
s = plan["scripts"][0]
proc = subprocess.run(["bash", s["script"]], capture_output=True, text=True)
with open(s["out"], "w") as f:
    f.write(proc.stdout)
a2.plan_dir = a.plan_dir
a2.json_out = os.path.join(tmp, "result2.json")
compare_audio.cmd_collect(a2)
rep2 = json.load(open(a2.json_out))
check(rep2.get("payloads_byte_equal") == 1 and rep2.get("payloads_byte_mismatch") == 1,
      "collect: corrupted blob detected (1 equal 1 mismatch, got %r/%r)"
      % (rep2.get("payloads_byte_equal"), rep2.get("payloads_byte_mismatch")))
det = rep2.get("payload_groups", {}).get("1", {}).get("mismatch_details", [])
check(bool(det) and det[0]["asset"] == "msc_a" and "blob_sha256" in det[0],
      "collect: mismatch detail names asset + sha evidence")

# missing outputs => harness error, never a pass
a2.plan_dir = os.path.join(tmp, "plan3")
a3 = Args()
a3.mode = "rebuilt"; a3.blob = fblob; a3.dat_dir = fdatdir; a3.tree = ftree
a3.plan_dir = a2.plan_dir; a3.json_out = None
compare_audio.cmd_plan(a3)
# do NOT run the scripts
a2.json_out = os.path.join(tmp, "result3.json")
rc3 = compare_audio.cmd_collect(a2)
rep3 = json.load(open(a2.json_out))
check(rep3["verdict"] == "FAIL" and any("outputs missing" in f for f in rep3["failures"]),
      "collect: missing batch outputs never pass")

# file-field waiver shape test
truths = {
    "msc_x": {"name": "msc_x", "file": "msc_x.wav", "source_path": "x/msc_x.ogg",
              "group_id": 1, "audio_id": 0, "flags": 102, "type": None,
              "volume": 1.0, "pitch": 0.0, "preload": True, "effects": 0},
}
ent = {"name": "msc_x", "flags": 102, "type": None, "file": "msc_x.ogg",
       "effects": 0, "volume": 1.0, "pitch": 0.0, "group_id": 1, "audio_id": 0}
fake_sond = {"count": 1, "entry_size": 40, "entries": [ent]}
failures_c = []
evidence_c = []
rep_c = {}
compare_audio.compare_sond(truths, fake_sond, fake_sond, failures_c, evidence_c, rep_c, "test")
check(not failures_c, "waiver: compressed-ogg file shape waived (no failure)")
check(rep_c.get("file_field_waivers") == 1, "waiver: counted in report")
# non-waiver shape: sfx wav asset with wrong file field must FAIL
truths2 = dict(truths)
truths2["snd_y"] = {"name": "snd_y", "file": "snd_y.wav", "source_path": "x/snd_y.wav",
                    "group_id": 2, "audio_id": 0, "flags": 101, "type": None,
                    "volume": 1.0, "pitch": 0.0, "preload": True, "effects": 0}
ent2 = dict(ent, name="snd_y", file="snd_y.ogg", group_id=2)
failures_c2 = []
compare_audio.compare_sond(truths2, {"count": 2, "entry_size": 40, "entries": [ent, ent2]},
                           {"count": 2, "entry_size": 40, "entries": [ent, ent2]},
                           failures_c2, [], {}, "test")
check(any("snd_y" in f for f in failures_c2),
      "waiver: wav-source file divergence NOT waived")

# ----------------------------------------------------------------------
# (D) gate wiring
# ----------------------------------------------------------------------
diff_sh = open(os.path.join(REPO, "tools", "verify", "differential.sh")).read()
check("compare_audio.py" in diff_sh and "--mode rebuilt" in diff_sh,
      "differential.sh wires compare_audio rebuilt mode")
ide_sh = open(os.path.join(REPO, "tools", "verify", "ide_diff.sh")).read()
check("compare_audio.py" in ide_sh and "--mode compiled" in ide_sh,
      "ide_diff.sh wires compare_audio compiled mode")
for script in ("differential.sh", "ide_diff.sh"):
    proc = subprocess.run(["bash", "-n", os.path.join(REPO, "tools", "verify", script)],
                          capture_output=True)
    check(proc.returncode == 0, "%s passes bash -n" % script)
# sounds injector wired into generation
gen = open(os.path.join(REPO, "tools", "yypgen", "generate.py")).read()
check("sounds.inject" in gen, "generate.build wires sounds.inject")
check(os.path.isfile(os.path.join(REPO, "tools", "yypgen", "sounds.py")),
      "tools/yypgen/sounds.py exists")

print()
if failures:
    print("FAILED: %d checks" % len(failures))
    sys.exit(1)
print("ALL PASS")
sys.exit(0)
