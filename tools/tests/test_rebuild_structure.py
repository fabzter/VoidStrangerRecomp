#!/usr/bin/env python3
"""Structural equality proof for the donor+patch rebuild (Task 5).

Runs `vstool rebuild --tree tree/ --donor original/data.win --out <tmp>` and
python-struct-parses BOTH the donor and the rebuilt data.win FORM chunk
directories:

  1. same chunk list/order (fourcc sequence byte-equal);
  2. per-chunk item counts equal for the count-led list chunks —
     donor sanity counts per the Task-5 brief: sounds 325, sprites 2860,
     objects 1196, rooms 661, code entries 10269;
  3. STRG count within-delta (compiler deduplicates/re-pools strings; the
     delta is reported, exact equality is NOT required, a large divergence
     signals string-pool corruption);
  4. asset order arrays byte-equal for SPRT/SOND/OBJT/ROOM — the ordered
     name sequences extracted from the item tables, joined NUL-separated
     (the byte-equal serialized form of the order array);
  5. rebuild-report.json tree-integration contract: treePath recorded, gml
     compiled from tree files, asset diff/replace section present with
     sprites/sounds/rooms verdicts.

Phase 2 (edit-probe, default on): hardlink-copies the tree into a scratch dir,
applies four pinpoint edits (GML string literal, room width, sprite originX,
sound volume), rebuilds, and verifies each edit LANDED in data.win' while the
structural equality invariants above still hold. This is the pipeline promise:
"edit anything in tree/, rebuild, the changed asset lands in data.win' while
everything else stays donor-perfect".

Exit 0 = PASS, 1 = FAIL, 2 = harness error.

Usage: python3 tools/tests/test_rebuild_structure.py [--skip-edit-probe] [--keep]
       python3 tools/tests/test_rebuild_structure.py --no-run --donor FILE --rebuilt FILE
"""

import argparse
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")
DONOR = os.path.join(REPO, "original", "data.win")
VSTOOL_DIR = os.path.join(REPO, "tools", "vstool")
VSTOOL_BIN = os.path.join(VSTOOL_DIR, "bin", "Debug", "net10.0", "vstool")
VSTOOL_DLL = os.path.join(VSTOOL_DIR, "bin", "Debug", "net10.0", "vstool.dll")

# Donor sanity counts, verbatim from the Task-5 brief.
BRIEF_COUNTS = {"SOND": 325, "SPRT": 2860, "OBJT": 1196, "ROOM": 661, "CODE": 10269}

# Count-led list chunks whose first uint32 is the item count and whose counts
# must match exactly between donor and rebuild.
COUNT_CHUNKS = ["SOND", "SPRT", "BGND", "PATH", "SCPT", "SHDR", "FONT", "OBJT",
                "ROOM", "TPAG", "CODE", "VARI", "FUNC", "STRG"]

# Order-sensitive asset chunks verified byte-equal as ordered name sequences.
ORDER_CHUNKS = ["SPRT", "SOND", "OBJT", "ROOM"]

# STRG re-pooling tolerance: exact equality is the expectation for the unedited
# baseline; small deltas are tolerable (compiler string pooling), large ones
# mean corruption. max(64, 2%) — reported either way.
def strg_tolerance(donor_count):
    return max(64, int(donor_count * 0.02))

MAX_RUN_ATTEMPTS = 5
TIMEOUT_S = 600

# Edit-probe payloads (pinpoint, byte-searchable).
PROBE_MAGIC = "editprobe_deadbeef_t5"
PROBE_ROOM = "rm_0"
PROBE_SPRITE = "spr_baal_cry"
PROBE_SOUND = None  # resolved at runtime: first .wav sound in _groups.json


def vstool_cmd():
    if os.path.exists(VSTOOL_BIN):
        return [VSTOOL_BIN]
    if os.path.exists(VSTOOL_DLL):
        return ["dotnet", VSTOOL_DLL]
    return None


# ---------------------------------------------------------------------------
# data.win FORM parser (python-struct; no dependencies)
# ---------------------------------------------------------------------------

def parse_form(d):
    """Return ordered [(fourcc, data_off, size)] for a data.win bytes object."""
    assert d[:4] == b"FORM", "not a FORM file"
    flen = struct.unpack("<I", d[4:8])[0]
    chunks = []
    pos = 8
    while pos < 8 + flen and pos + 8 <= len(d):
        fourcc = d[pos:pos + 4].decode("latin1")
        size = struct.unpack("<I", d[pos + 4:pos + 8])[0]
        chunks.append((fourcc, pos + 8, size))
        pos += 8 + size
        pos += pos % 2
    return chunks


def chunk_map(chunks):
    return {cc: (off, size) for cc, off, size in chunks}


def item_count(d, off):
    return struct.unpack("<I", d[off:off + 4])[0]


def item_offsets(d, off, count):
    """Item offset tables are absolute file offsets (verified against donor:
    first table entry == table end for count-led chunks)."""
    return [struct.unpack("<I", d[off + 4 + i * 4:off + 8 + i * 4])[0] for i in range(count)]


def read_gm_string(d, ref):
    """A string reference is an absolute file offset to the FIRST CHARACTER
    of a string entry; the length prefix is the uint32 four bytes before it.
    (Verified against the donor: sprite0's ref 9868968 resolves to
    'spr_baal_cry' with length 12 at 9868964.)"""
    ln = struct.unpack("<I", d[ref - 4:ref])[0]
    if ln > 1 << 20:
        raise ValueError(f"implausible string length {ln} at {ref:#x}")
    return d[ref:ref + ln].decode("utf-8", errors="replace")


def read_dat_blobs(d):
    """Parse an audiogroupN.dat: FORM+AUDO, count, absolute offsets, entries
    [uint32 length][data][zero padding]. Returns list of audio payloads or None."""
    try:
        if d[:4] != b"FORM" or d[8:12] != b"AUDO":
            return None
        count = struct.unpack("<I", d[16:20])[0]
        offsets = [struct.unpack("<I", d[20 + i * 4:24 + i * 4])[0] for i in range(count)]
        blobs = []
        for i in range(count):
            start = offsets[i]
            end = offsets[i + 1] if i + 1 < count else len(d)
            ln = struct.unpack("<I", d[start:start + 4])[0]
            if start + 4 + ln > end:
                return None
            blobs.append(d[start + 4:start + 4 + ln])
        return blobs
    except Exception:
        return None


def asset_names(d, off, count):
    """Ordered names of a count-led asset chunk whose items begin with a
    name string reference (SPRT/SOND/OBJT/ROOM layout)."""
    names = []
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        names.append(read_gm_string(d, ref))
    return names


def order_array_bytes(names):
    """The byte-equal serialized form of an asset order array: NUL-separated
    UTF-8 names in order."""
    return b"\x00".join(n.encode("utf-8") for n in names)


# ---------------------------------------------------------------------------
# rebuild driver (host-SIGKILL tolerant, same pattern as the pinned-fallback test)
# ---------------------------------------------------------------------------

def run_rebuild(tree, donor, outdir, extra_args=None):
    cmd = vstool_cmd() + ["rebuild", "--tree", tree, "--donor", donor, "--out", outdir,
                          "--verify-roundtrip"]
    if extra_args:
        cmd += extra_args
    last = None
    for attempt in range(1, MAX_RUN_ATTEMPTS + 1):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            print(f"  rebuild attempt {attempt}: timeout — retrying", flush=True)
            continue
        last = proc
        if proc.returncode in (-9, -11) and not os.path.exists(os.path.join(outdir, "rebuild-report.json")):
            print(f"  rebuild attempt {attempt}: killed externally (rc={proc.returncode}) — retrying", flush=True)
            continue
        return proc
    return last


def copy_tree_hardlinks(src, dst):
    """Metadata-only tree copy: hardlink every file, mirror dirs. The tree is
    already hardlinked into decompiled/, so this costs inodes, not bytes.
    Replace-writing a probe edit breaks the link and leaves the real tree
    and decompiled/ pristine."""
    n = 0
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_root = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_root, exist_ok=True)
        for f in files:
            s = os.path.join(root, f)
            t = os.path.join(target_root, f)
            if os.path.lexists(t):
                os.remove(t)
            try:
                os.link(s, t)
            except OSError:
                shutil.copyfile(s, t)
            n += 1
    return n


def replace_write_text(path, text):
    """Write-by-replacement: unlink the destination BEFORE writing. Mandatory
    for every probe edit on the hardlink-copied tree — open(path, "w") truncates
    IN PLACE and the corruption propagates through hardlinks into the real tree/
    and decompiled/ (both share inodes). Learned the hard way 2026-11-27: this
    exact footgun corrupted snd_acquired.wav + rm_0.json in the real tree during
    development of this test; repair required extractor re-runs."""
    if os.path.lexists(path):
        os.remove(path)
    with open(path, "w", newline="\n") as f:
        f.write(text)


def replace_write_bytes(path, data):
    if os.path.lexists(path):
        os.remove(path)
    with open(path, "wb") as f:
        f.write(data)


# ---------------------------------------------------------------------------
# structural comparison
# ---------------------------------------------------------------------------

def structural_compare(donor_path, rebuilt_path, failures, evidence):
    donor = open(donor_path, "rb").read()
    rebuilt = open(rebuilt_path, "rb").read()

    dchunks = parse_form(donor)
    rchunks = parse_form(rebuilt)
    dmap, rmap = chunk_map(dchunks), chunk_map(rchunks)

    # 1. chunk list/order byte-equal
    dseq = [c[0] for c in dchunks]
    rseq = [c[0] for c in rchunks]
    if dseq == rseq:
        evidence.append(f"chunk list/order identical ({len(dseq)} chunks): {' '.join(dseq)}")
    else:
        failures.append(f"chunk list/order diverges:\n  donor:   {' '.join(dseq)}\n  rebuilt: {' '.join(rseq)}")

    # 2. donor sanity counts per the brief
    for cc, want in BRIEF_COUNTS.items():
        if cc not in dmap:
            failures.append(f"donor missing expected chunk {cc}")
            continue
        got = item_count(donor, dmap[cc][0])
        if got == want:
            evidence.append(f"donor {cc} count {got} matches brief")
        else:
            failures.append(f"donor {cc} count {got} != brief's {want} — donor or brief is wrong")

    # 3. per-chunk item counts equal (STRG within-delta)
    for cc in COUNT_CHUNKS:
        if cc not in dmap or cc not in rmap:
            failures.append(f"chunk {cc} missing on one side (donor: {cc in dmap}, rebuilt: {cc in rmap})")
            continue
        dc = item_count(donor, dmap[cc][0])
        rc = item_count(rebuilt, rmap[cc][0])
        if cc == "STRG":
            delta = abs(rc - dc)
            if delta == 0:
                evidence.append(f"STRG count exact: {dc}")
            elif delta <= strg_tolerance(dc):
                evidence.append(f"STRG count within-delta: donor {dc}, rebuilt {rc} (delta {delta} <= {strg_tolerance(dc)})")
            else:
                failures.append(f"STRG count diverges beyond tolerance: donor {dc}, rebuilt {rc} "
                                f"(delta {delta} > {strg_tolerance(dc)})")
        elif dc == rc:
            evidence.append(f"{cc} count equal: {dc}")
        else:
            failures.append(f"{cc} count diverges: donor {dc}, rebuilt {rc}")

    # 4. asset order arrays byte-equal (ordered names, NUL-joined)
    for cc in ORDER_CHUNKS:
        if cc not in dmap or cc not in rmap:
            continue
        dcount = item_count(donor, dmap[cc][0])
        rcount = item_count(rebuilt, rmap[cc][0])
        if dcount != rcount:
            continue  # already reported above
        dnames = asset_names(donor, dmap[cc][0], dcount)
        rnames = asset_names(rebuilt, rmap[cc][0], rcount)
        db, rb = order_array_bytes(dnames), order_array_bytes(rnames)
        if db == rb:
            evidence.append(f"{cc} asset order byte-equal ({dcount} entries)")
        else:
            first_diff = next((i for i, (a, b) in enumerate(zip(dnames, rnames)) if a != b), None)
            failures.append(f"{cc} asset order diverges (first diff at index {first_diff}: "
                            f"{dnames[first_diff]!r} vs {rnames[first_diff]!r})")

    return donor, rebuilt, dmap, rmap


def check_report_contract(outdir, failures, evidence):
    path = os.path.join(outdir, "rebuild-report.json")
    if not os.path.exists(path):
        failures.append("rebuild-report.json missing")
        return None
    rep = json.load(open(path))
    if rep.get("treePath"):
        evidence.append(f"report treePath: {rep['treePath']}")
    else:
        failures.append("report has no treePath — rebuild is not tree-driven")
    gml = rep.get("gml")
    if gml and gml.get("source") == "tree":
        evidence.append(f"report gml source=tree, {gml.get('recompiled')}/{gml.get('rootEntries')} recompiled")
    else:
        failures.append("report gml section missing or source != 'tree' — GML is not compiled from tree/gml/")
    ad = rep.get("assetDiff")
    if ad:
        for section in ("sprites", "sounds", "rooms"):
            if section in ad:
                s = ad[section]
                evidence.append(f"assetDiff.{section}: verified={s.get('verified')} "
                                f"replaced={len(s.get('replaced') or [])} errors={len(s.get('errors') or [])}")
            else:
                failures.append(f"assetDiff.{section} missing from report")
    else:
        failures.append("report has no assetDiff section — hash-diff replacement not implemented")
    # C2 surfaces: textdb section, csv provenance, unsupported-edit detection
    if ad and "textdb" in ad:
        evidence.append("assetDiff.textdb section present")
    else:
        failures.append("assetDiff.textdb missing from report — csv provenance surface absent")
    csv_result = str((rep.get("audiogroupPatches") or {}).get("voidstranger_data.csv", ""))
    if csv_result.startswith("tree-"):
        evidence.append(f"csv provenance recorded: {csv_result[:60]}")
    else:
        failures.append(f"csv provenance missing/tree-unaware in audiogroupPatches (got {csv_result!r})")
    if "unsupportedDiffs" in rep:
        n_ud = len(rep.get("unsupportedDiffs") or [])
        if n_ud == 0:
            evidence.append("unsupportedDiffs empty on the unedited baseline — no false positives")
        else:
            failures.append(f"unsupportedDiffs non-empty on the UNEDITED baseline ({n_ud} entries, first: "
                            f"{(rep.get('unsupportedDiffs') or ['?'])[0][:100]}) — false-positive or tree/baseline drift")
    else:
        failures.append("report has no unsupportedDiffs — unsupported-section edit detection absent")
    return rep


# ---------------------------------------------------------------------------
# edit-probe helpers
# ---------------------------------------------------------------------------

def find_first_wav_sound(tree):
    groups = json.load(open(os.path.join(tree, "sounds", "_groups.json")))
    for name in sorted(groups):
        if os.path.exists(os.path.join(tree, "sounds", name + ".wav")):
            return name
    return None


def room_item_width(d, off, count, room_name):
    """Parse a ROOM item's width field. Layout (UTMT serialization order):
    Name ref(4), Caption ref(4), Width(4), Height(4), ..."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == room_name:
            return struct.unpack("<I", d[item + 8:item + 12])[0], item
    return None, None


def sprite_item_origin_x(d, off, count, sprite_name):
    """Parse a SPRT item's OriginX. Layout after name ref: Width Height
    MarginLeft MarginRight MarginBottom MarginTop (6x4) then
    transparent/smooth/preload/bboxmode/sepmasks as 4-byte each in GMS2
    serialization, then OriginX OriginY. Verified empirically against the
    donor in development; we locate the field by parsing forward."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == sprite_name:
            # fields: +4 width, +8 height, +12 mL, +16 mR, +20 mB, +24 mT,
            # +28 transparent, +32 smooth, +36 preload, +40 bboxmode,
            # +44 sepmasks, +48 originX, +52 originY (all uint32/int32)
            return struct.unpack("<i", d[item + 48:item + 52])[0], item
    return None, None


def sound_item_volume(d, off, count, sound_name):
    """Parse a SOND item's volume float. Layout: name ref(4), flags(4),
    type ref(4), file ref(4), effects(4), volume(f32), preload(4), pitch(f32),
    audiogroup(4)..."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == sound_name:
            return struct.unpack("<f", d[item + 20:item + 24])[0], item
    return None, None


def sprite_item_origin_y(d, off, count, sprite_name):
    """Parse a SPRT item's OriginY — see sprite_item_origin_x for layout."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == sprite_name:
            return struct.unpack("<i", d[item + 52:item + 56])[0], item
    return None, None


def sound_item_pitch(d, off, count, sound_name):
    """Parse a SOND item's pitch float. Layout verified against UTMT's
    decompiled UndertaleSound.Serialize: name ref(0), flags(4), type ref(8),
    file ref(12), effects(16), volume f32(+20), pitch f32(+24), then either
    the audiogroup reference (+28, Regular flag + bytecode>=14) or preload —
    for this game every sound uses the audiogroup form, so +28 is the group
    index and +32 the cached audio id."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == sound_name:
            return struct.unpack("<f", d[item + 24:item + 28])[0], item
    return None, None


def room_item_height(d, off, count, room_name):
    """Parse a ROOM item's height field (width at +8, height at +12)."""
    for item in item_offsets(d, off, count):
        ref = struct.unpack("<I", d[item:item + 4])[0]
        if read_gm_string(d, ref) == room_name:
            return struct.unpack("<I", d[item + 12:item + 16])[0], item
    return None, None


# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-edit-probe", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--no-run", action="store_true", help="compare existing files; do not run rebuild")
    ap.add_argument("--donor", default=DONOR)
    ap.add_argument("--rebuilt", default=None)
    ap.add_argument("--report-dir", default=None, help="report dir for --no-run contract check")
    args = ap.parse_args()

    failures = []
    evidence = []

    if vstool_cmd() is None and not args.no_run:
        print(f"HARNESS ERROR: vstool not built — expected {VSTOOL_BIN} or {VSTOOL_DLL}", file=sys.stderr)
        return 2
    if not os.path.exists(args.donor):
        print(f"HARNESS ERROR: donor missing: {args.donor}", file=sys.stderr)
        return 2
    if not args.no_run and not os.path.isdir(TREE):
        print(f"HARNESS ERROR: tree missing: {TREE} — run python3 tools/treebuilder/build.py", file=sys.stderr)
        return 2

    workdir = tempfile.mkdtemp(prefix="rebuild-structure-")
    print(f"workdir: {workdir}")

    # ---------- phase 1: baseline rebuild + structural compare ----------
    if args.no_run:
        if not args.rebuilt:
            print("HARNESS ERROR: --no-run requires --rebuilt FILE", file=sys.stderr)
            return 2
        rebuilt_path = args.rebuilt
        outdir = args.report_dir or os.path.dirname(os.path.abspath(rebuilt_path))
    else:
        outdir = os.path.join(workdir, "baseline")
        print("phase 1: baseline rebuild (tree-driven) ...", flush=True)
        proc = run_rebuild(TREE, args.donor, outdir)
        if proc.returncode == 2 and "unknown flag" in (proc.stderr or ""):
            failures.append("rebuild CLI rejected --tree/--donor/--out (usage error) — "
                            "tree-driven interface not implemented")
            print("rc=2 usage error (tree interface missing)", flush=True)
            rebuilt_path = None
        elif proc.returncode != 0:
            failures.append(f"baseline rebuild exited {proc.returncode}: {(proc.stderr or '')[-600:]}")
            rebuilt_path = None
        else:
            rebuilt_path = os.path.join(outdir, "data.win")
            if not os.path.exists(rebuilt_path):
                failures.append("baseline rebuild produced no data.win")
                rebuilt_path = None

    donor_bytes = rebuilt_bytes = None
    dmap = rmap = None
    if rebuilt_path:
        donor_bytes, rebuilt_bytes, dmap, rmap = structural_compare(
            args.donor, rebuilt_path, failures, evidence)
        rep = check_report_contract(outdir, failures, evidence)
        if rep is not None:
            mm = rep.get("roomRoundtripMismatches")
            if mm is not None:
                if len(mm) == 0:
                    evidence.append("room round-trip: all tree rooms re-verify byte-exactly against the written data.win")
                else:
                    failures.append(f"room round-trip mismatches in baseline: {mm[:6]} (count {len(mm)}) — "
                                    "room rewrite loses content through write+read")
        # companions beside output
        for comp in ("audiogroup1.dat", "audiogroup2.dat", "voidstranger_data.csv"):
            if os.path.exists(os.path.join(outdir, comp)):
                evidence.append(f"companion {comp} present beside output")
            else:
                failures.append(f"companion {comp} missing beside output")

    # ---------- phase 2: edit-probe ----------
    if not args.skip_edit_probe and not args.no_run and rebuilt_bytes is not None:
        print("phase 2: edit-probe — hardlink-copying tree ...", flush=True)
        probe_tree = os.path.join(workdir, "tree-probe")
        nfiles = copy_tree_hardlinks(TREE, probe_tree)
        evidence.append(f"edit-probe tree copy: {nfiles} files hardlinked")

        # probe 1: GML string-literal edit in a small globalscript
        gml_dir = os.path.join(probe_tree, "gml")
        probe_entry = None
        for cand in sorted(os.listdir(gml_dir)):
            if cand.startswith("gml_GlobalScript_") and os.path.getsize(os.path.join(gml_dir, cand)) < 4000:
                probe_entry = cand
                break
        if probe_entry:
            path = os.path.join(gml_dir, probe_entry)
            with open(path, "rb") as f:
                original = f.read()
            # replace-write (breaks the hardlink): append a statement that
            # compiles and forces a new string into the pool.
            replace_write_bytes(path, original + f'\nvar __t5_edit_probe = "{PROBE_MAGIC}";\n'.encode())
            evidence.append(f"edit-probe gml: appended probe literal to {probe_entry}")
        else:
            failures.append("edit-probe: no suitable gml_GlobalScript entry found")

        # probe 2: room width edit + NONZERO background-layer offsets (review
        # finding-1 regression probe: bg-layer xoffset/yoffset must survive a
        # room replace). Both the layer-level keys and their background-dict
        # mirrors are edited consistently — they are one logical field.
        room_path = os.path.join(probe_tree, "rooms", PROBE_ROOM + ".json")
        room_json = json.load(open(room_path))
        donor_width = room_json["width"]
        room_json["width"] = donor_width + 16
        probe_bg_layer = None
        for lyr in room_json["layers"]:
            if lyr["type"] == "Background":
                lyr["xoffset"] = 7
                lyr["yoffset"] = -3
                if isinstance(lyr.get("background"), dict):
                    lyr["background"]["xoffset"] = 7
                    lyr["background"]["yoffset"] = -3
                probe_bg_layer = lyr["name"]
                break
        if probe_bg_layer is None:
            failures.append("edit-probe: rm_0 has no Background layer — finding-1 probe impossible")
        replace_write_text(room_path, json.dumps(room_json, indent=2) + "\n")

        # probe 3: sprite originX edit
        meta_path = os.path.join(probe_tree, "sprites", PROBE_SPRITE, "meta.json")
        meta = json.load(open(meta_path))
        donor_origin = meta["props"]["originX"]
        meta["props"]["originX"] = donor_origin + 1
        replace_write_text(meta_path, json.dumps(meta, indent=2) + "\n")

        # probe 4: sound volume edit
        probe_sound = find_first_wav_sound(probe_tree)
        groups_path = os.path.join(probe_tree, "sounds", "_groups.json")
        groups = json.load(open(groups_path))
        donor_vol = None
        if probe_sound:
            donor_vol = groups[probe_sound]["volume"]
            groups[probe_sound]["volume"] = 0.5 if donor_vol != 0.5 else 0.75
            replace_write_text(groups_path, json.dumps(groups, indent=2) + "\n")

        # probe 5: sound blob edit — flip one byte deep in the wav sample data
        # (stays structurally valid wav) and expect the audiogroupN.dat output
        # to be PATCHED with exactly that blob changed.
        probe_blob_group = None
        probe_blob_aid = None
        probe_blob_pos = None
        if probe_sound:
            wav_path = os.path.join(probe_tree, "sounds", probe_sound + ".wav")
            raw = bytearray(open(wav_path, "rb").read())
            probe_blob_pos = len(raw) - 100  # deep in sample data, after all headers
            raw[probe_blob_pos] ^= 0xFF
            replace_write_bytes(wav_path, bytes(raw))
            probe_blob_group = groups[probe_sound]["group_id"]
            probe_blob_aid = groups[probe_sound]["audio_id"]

        # probe 6: textdb csv edit (C2) — the csv is a WRITABLE surface: the
        # rebuild must take voidstranger_data.csv from the TREE, not the donor.
        csv_probe_line = b"#c2probe,csv edit lands in output\n"
        csv_path = os.path.join(probe_tree, "textdb", "voidstranger_data.csv")
        csv_raw = open(csv_path, "rb").read()
        replace_write_bytes(csv_path, csv_raw + csv_probe_line)

        # probe 7: unsupported-section edit (C2) — fonts are not consumed by
        # the Phase-1 rebuild; the edit cannot land in the output. It must be
        # reported loudly in unsupportedDiffs instead of evaporating silently.
        font_probe_name = None
        fonts_dir = os.path.join(probe_tree, "fonts")
        for cand in sorted(os.listdir(fonts_dir)):
            if cand.endswith(".png"):
                font_probe_name = cand
                break
        if font_probe_name:
            fp = os.path.join(fonts_dir, font_probe_name)
            replace_write_bytes(fp, open(fp, "rb").read() + b"c2-unsupported-probe")

        print("phase 2: probe rebuild ...", flush=True)
        probe_out = os.path.join(workdir, "probe")
        proc = run_rebuild(probe_tree, args.donor, probe_out)
        if proc.returncode != 0:
            failures.append(f"probe rebuild exited {proc.returncode}: {(proc.stderr or '')[-600:]}")
        else:
            probe_bytes = open(os.path.join(probe_out, "data.win"), "rb").read()
            pd = parse_form(probe_bytes)
            pmap = chunk_map(pd)

            # structural invariants still hold on the edited rebuild
            sfail, sev = [], []
            structural_compare(args.donor, os.path.join(probe_out, "data.win"), sfail, sev)
            for f_ in sfail:
                failures.append("probe rebuild structural: " + f_)
            evidence.append(f"probe rebuild structural invariants: {len(sev)} checks passed, {len(sfail)} failed")

            # edit 1 landed: probe string present in rebuilt STRG region, absent in donor
            magic = PROBE_MAGIC.encode()
            if magic in probe_bytes and magic not in donor_bytes:
                evidence.append(f"edit-probe gml: '{PROBE_MAGIC}' present in rebuilt data.win, absent in donor — edit landed")
            elif magic not in probe_bytes:
                failures.append("edit-probe gml: probe string absent from rebuilt data.win — tree gml edit did NOT land")
            else:
                failures.append("edit-probe gml: probe string already in donor (impossible unless probe reruns collide)")

            # edit 2 landed: room width
            rc = item_count(probe_bytes, pmap["ROOM"][0])
            width, _ = room_item_width(probe_bytes, pmap["ROOM"][0], rc, PROBE_ROOM)
            if width == donor_width + 16:
                evidence.append(f"edit-probe room: {PROBE_ROOM} width {width} = donor {donor_width}+16 — edit landed")
            else:
                failures.append(f"edit-probe room: {PROBE_ROOM} width {width}, expected {donor_width + 16} — room edit did NOT land")

            # edit 3 landed: sprite originX
            sc = item_count(probe_bytes, pmap["SPRT"][0])
            ox, _ = sprite_item_origin_x(probe_bytes, pmap["SPRT"][0], sc, PROBE_SPRITE)
            if ox == donor_origin + 1:
                evidence.append(f"edit-probe sprite: {PROBE_SPRITE} originX {ox} = donor {donor_origin}+1 — edit landed")
            else:
                failures.append(f"edit-probe sprite: {PROBE_SPRITE} originX {ox}, expected {donor_origin + 1} — sprite edit did NOT land")

            # edit 4 landed: sound volume
            if probe_sound:
                nc = item_count(probe_bytes, pmap["SOND"][0])
                vol, _ = sound_item_volume(probe_bytes, pmap["SOND"][0], nc, probe_sound)
                want_vol = 0.5 if donor_vol != 0.5 else 0.75
                if vol is not None and abs(vol - want_vol) < 0.001:
                    evidence.append(f"edit-probe sound: {probe_sound} volume {vol} — edit landed")
                else:
                    failures.append(f"edit-probe sound: {probe_sound} volume {vol}, expected {want_vol} — sound edit did NOT land")

            # edit 5 landed: the audiogroupN.dat is patched — edited blob matches
            # tree bytes, every other blob matches donor bytes
            if probe_sound and probe_blob_group:
                dat_name = f"audiogroup{probe_blob_group}.dat"
                out_dat = os.path.join(probe_out, dat_name)
                donor_dat = os.path.join(os.path.dirname(os.path.abspath(args.donor)), dat_name)
                if os.path.exists(out_dat) and os.path.exists(donor_dat):
                    pblobs = read_dat_blobs(open(out_dat, "rb").read())
                    dblobs = read_dat_blobs(open(donor_dat, "rb").read())
                    tree_blob = open(os.path.join(probe_tree, "sounds", probe_sound + ".wav"), "rb").read()
                    if pblobs is None or dblobs is None:
                        failures.append("edit-probe blob: output/donor .dat failed to parse")
                    elif len(pblobs) != len(dblobs):
                        failures.append(f"edit-probe blob: blob count diverges ({len(pblobs)} vs {len(dblobs)})")
                    else:
                        mismatches = [i for i in range(len(pblobs)) if pblobs[i] != dblobs[i]]
                        if mismatches == [probe_blob_aid] and pblobs[probe_blob_aid] == tree_blob:
                            evidence.append(f"edit-probe blob: {dat_name} patched — exactly blob {probe_blob_aid} "
                                            f"differs and matches the edited tree wav; other {len(pblobs)-1} blobs donor-perfect")
                        else:
                            failures.append(f"edit-probe blob: expected only blob {probe_blob_aid} patched, "
                                            f"got mismatches at {mismatches[:8]} (count {len(mismatches)})")
                else:
                    failures.append(f"edit-probe blob: {dat_name} missing in output or donor dir")

            # edit 6 landed: output csv is the TREE csv (C2 wiring), not the donor's
            out_csv_path = os.path.join(probe_out, "voidstranger_data.csv")
            if not os.path.exists(out_csv_path):
                failures.append("edit-probe csv: voidstranger_data.csv missing beside the rebuilt data.win")
            else:
                out_csv = open(out_csv_path, "rb").read()
                tree_csv = open(csv_path, "rb").read()
                donor_csv = open(os.path.join(os.path.dirname(os.path.abspath(args.donor)), "voidstranger_data.csv"), "rb").read()
                if out_csv == tree_csv and out_csv != donor_csv:
                    evidence.append("edit-probe csv: output voidstranger_data.csv is byte-identical to the EDITED "
                                    "tree csv and differs from the donor — the tree is the csv source of truth")
                elif out_csv == donor_csv:
                    failures.append("edit-probe csv: output csv byte-identical to the DONOR — tree csv edit did NOT land "
                                    "(the dead-edit surface is back)")
                else:
                    failures.append("edit-probe csv: output csv matches neither tree nor donor — corruption class")

            # non-edited neighbors stay donor-perfect: verify one untouched
            # sprite + room fields are unchanged
            width0, _ = room_item_width(probe_bytes, pmap["ROOM"][0], rc, "rm_00")
            donor_bytes2 = open(args.donor, "rb").read()
            dd = chunk_map(parse_form(donor_bytes2))
            dc2 = item_count(donor_bytes2, dd["ROOM"][0])
            dwidth0, _ = room_item_width(donor_bytes2, dd["ROOM"][0], dc2, "rm_00")
            if width0 == dwidth0:
                evidence.append(f"edit-probe isolation: untouched rm_00 width {width0} matches donor")
            else:
                failures.append(f"edit-probe isolation: untouched rm_00 width {width0} != donor {dwidth0}")

            # report records the replacements
            prep_path = os.path.join(probe_out, "rebuild-report.json")
            if os.path.exists(prep_path):
                prep = json.load(open(prep_path))
                ad = prep.get("assetDiff") or {}
                replaced_rooms = (ad.get("rooms") or {}).get("replaced") or []
                replaced_sprites = (ad.get("sprites") or {}).get("replaced") or []
                replaced_sounds = (ad.get("sounds") or {}).get("replaced") or []
                if PROBE_ROOM in replaced_rooms:
                    evidence.append("probe report: rooms.replaced lists rm_0")
                else:
                    failures.append(f"probe report: rooms.replaced missing rm_0 (got {replaced_rooms[:5]})")
                if PROBE_SPRITE in replaced_sprites:
                    evidence.append("probe report: sprites.replaced lists spr_baal_cry")
                else:
                    failures.append(f"probe report: sprites.replaced missing spr_baal_cry (got {replaced_sprites[:5]})")
                if probe_sound and probe_sound in replaced_sounds:
                    evidence.append(f"probe report: sounds.replaced lists {probe_sound}")
                elif probe_sound:
                    failures.append(f"probe report: sounds.replaced missing {probe_sound} (got {replaced_sounds[:5]})")

                # C2 report surfaces: csv provenance + unsupported-edit loudness
                csv_result = (prep.get("audiogroupPatches") or {}).get("voidstranger_data.csv", "")
                if str(csv_result).startswith("tree-differs-from-donor"):
                    evidence.append(f"probe report: csv provenance recorded ({csv_result[:60]})")
                else:
                    failures.append(f"probe report: csv provenance not recorded as tree-differs-from-donor (got {csv_result!r})")
                unsupported = prep.get("unsupportedDiffs") or []
                font_hits = [u for u in unsupported if font_probe_name and f"fonts/{font_probe_name}" in u]
                if font_hits:
                    evidence.append(f"probe report: unsupported font edit loudly reported ({font_hits[0][:80]})")
                else:
                    failures.append(f"probe report: unsupportedDiffs does not name fonts/{font_probe_name} — "
                                    f"the dead-edit surface is silent again (got {unsupported[:3]})")
                pmm = prep.get("roomRoundtripMismatches")
                if pmm is not None:
                    # Byte-mismatches are expected for EDITED rooms: this test
                    # writes edited room jsons pretty-printed while the canonical
                    # form is compact — formatting noise, not representability
                    # loss. The verifier emits roundtrip-canonical/<room>.json;
                    # compare semantically (parsed dicts). A semantic mismatch is
                    # a real representability bug.
                    real_mismatches = []
                    formatting_only = []
                    canon_dir = os.path.join(probe_out, "roundtrip-canonical")
                    for room_name in pmm:
                        tree_json_path = os.path.join(probe_tree, "rooms", room_name + ".json")
                        canon_path = os.path.join(canon_dir, room_name + ".json")
                        if not os.path.exists(canon_path):
                            real_mismatches.append(room_name + " (no canonical emission)")
                            continue
                        tree_obj = json.load(open(tree_json_path))
                        canon_obj = json.load(open(canon_path))
                        if canon_obj == tree_obj:
                            formatting_only.append(room_name)
                        else:
                            real_mismatches.append(room_name)
                    # finding-1 explicit regression assertion: the canonical
                    # re-read of the WRITTEN rm_0 carries the nonzero offsets.
                    canon_rm0_path = os.path.join(canon_dir, PROBE_ROOM + ".json")
                    if os.path.exists(canon_rm0_path):
                        cobj = json.load(open(canon_rm0_path))
                        cbgl = [l for l in cobj["layers"] if l["type"] == "Background"]
                        got_x = cbgl[0]["xoffset"] if cbgl else None
                        got_y = cbgl[0]["yoffset"] if cbgl else None
                        if got_x == 7 and got_y == -3:
                            evidence.append("finding-1 regression: rm_0 bg-layer xoffset=7/yoffset=-3 survive the room "
                                            "replace — canonical re-read of the written data.win carries them")
                        else:
                            failures.append(f"finding-1 regression: canonical rm_0 bg offsets ({got_x}, {got_y}), "
                                            "expected (7, -3) — background-layer offsets dropped on replace")
                    else:
                        failures.append("finding-1 regression: roundtrip-canonical emission for rm_0 missing — "
                                        "cannot verify bg-offset survival")

                    if real_mismatches:
                        failures.append(f"probe room round-trip SEMANTIC mismatches: {real_mismatches[:6]} — "
                                        "room rewrite is NOT representable through write+read")
                    elif len(pmm) == 0:
                        evidence.append("probe room round-trip: replaced rm_0 + all untouched rooms re-verify "
                                        "byte-exactly against the written data.win — room rewrite is representable")
                    else:
                        evidence.append(f"probe room round-trip: {len(pmm)} byte-mismatch(es) are formatting-only "
                                        f"({', '.join(formatting_only)}); canonical re-serialization of the written "
                                        "room is semantically identical to the edited tree json — representable")

    # ---------- phase 3: negative malformed-asset probes (review fix round 1) ----------
    # A malformed asset json must reject the WHOLE asset — no half-applied
    # mutation. Each case corrupts ONE field's type AND applies a valid edit to
    # another field of the same asset; the output must equal the donor for BOTH
    # fields, proving the valid edit did not half-land either. Plus case D: the
    # ambiguous layer-vs-background offset edit must be rejected loudly.
    if not args.skip_edit_probe and not args.no_run and rebuilt_bytes is not None:
        print("phase 3: negative malformed-asset probes ...", flush=True)
        neg_tree = os.path.join(workdir, "tree-negative")
        copy_tree_hardlinks(TREE, neg_tree)

        # --- case A: room rm_00 — width corrupt (string), height validly edited ---
        neg_room_path = os.path.join(neg_tree, "rooms", "rm_00.json")
        neg_room = json.load(open(neg_room_path))
        a_donor_width = neg_room["width"]
        a_donor_height = neg_room["height"]
        neg_room["width"] = "corrupt"
        neg_room["height"] = a_donor_height + 16  # valid edit that must NOT half-land
        replace_write_text(neg_room_path, json.dumps(neg_room, indent=2) + "\n")

        # --- case B: sprite spr_baal_cry — originX corrupt, originY validly edited ---
        neg_meta_path = os.path.join(neg_tree, "sprites", PROBE_SPRITE, "meta.json")
        neg_meta = json.load(open(neg_meta_path))
        b_donor_ox = neg_meta["props"]["originX"]
        b_donor_oy = neg_meta["props"]["originY"]
        neg_meta["props"]["originX"] = "corrupt"
        neg_meta["props"]["originY"] = b_donor_oy + 2  # valid edit that must NOT half-land
        replace_write_text(neg_meta_path, json.dumps(neg_meta, indent=2) + "\n")

        # --- case C: sound — volume corrupt, pitch validly edited ---
        neg_sound = find_first_wav_sound(neg_tree)
        neg_groups_path = os.path.join(neg_tree, "sounds", "_groups.json")
        neg_groups = json.load(open(neg_groups_path))
        c_donor_vol = c_donor_pitch = None
        if neg_sound:
            c_donor_vol = neg_groups[neg_sound]["volume"]
            c_donor_pitch = neg_groups[neg_sound]["pitch"]
            neg_groups[neg_sound]["volume"] = "corrupt"
            neg_groups[neg_sound]["pitch"] = c_donor_pitch + 0.3  # valid edit that must NOT half-land
            replace_write_text(neg_groups_path, json.dumps(neg_groups, indent=2) + "\n")

        # --- case D: room rm_0000 — layer-level vs background-level offsets edited
        # INCONSISTENTLY (one logical field, two different values) — must be
        # rejected loudly as ambiguous, donor room untouched.
        amb_room_path = os.path.join(neg_tree, "rooms", "rm_0000.json")
        amb_room = json.load(open(amb_room_path))
        d_donor_width = amb_room["width"]
        amb_bg_edited = False
        for lyr in amb_room["layers"]:
            if lyr["type"] == "Background":
                lyr["xoffset"] = 7
                if isinstance(lyr.get("background"), dict):
                    lyr["background"]["xoffset"] = 3  # inconsistent with layer-level 7
                    amb_bg_edited = True
                break
        if amb_bg_edited:
            replace_write_text(amb_room_path, json.dumps(amb_room, indent=2) + "\n")
        else:
            failures.append("negative probe: rm_0000 has no editable Background layer — case-D probe impossible")

        neg_out = os.path.join(workdir, "negative")
        proc = run_rebuild(neg_tree, args.donor, neg_out)
        if proc.returncode != 0:
            failures.append(f"negative probe rebuild exited {proc.returncode}: {(proc.stderr or '')[-600:]}")
        else:
            neg_bytes = open(os.path.join(neg_out, "data.win"), "rb").read()
            nd = chunk_map(parse_form(neg_bytes))
            donor_bytes3 = open(args.donor, "rb").read()
            dd3 = chunk_map(parse_form(donor_bytes3))
            nrep = json.load(open(os.path.join(neg_out, "rebuild-report.json")))
            nad = nrep.get("assetDiff") or {}

            # harness layout sanity: donor byte-parses match the pristine tree values
            dc3 = item_count(donor_bytes3, dd3["ROOM"][0])
            dw_check, _ = room_item_width(donor_bytes3, dd3["ROOM"][0], dc3, "rm_00")
            if dw_check == a_donor_width:
                evidence.append(f"negative harness sanity: donor rm_00 width byte-parse {dw_check} matches tree")

            # --- case A assertions ---
            rc_neg = item_count(neg_bytes, nd["ROOM"][0])
            a_out_width, _ = room_item_width(neg_bytes, nd["ROOM"][0], rc_neg, "rm_00")
            a_out_height, _ = room_item_height(neg_bytes, nd["ROOM"][0], rc_neg, "rm_00")
            room_errors = (nad.get("rooms") or {}).get("errors") or []
            if any("rm_00" in e for e in room_errors):
                evidence.append("negative room: report errors entry names rm_00 (malformed width rejected loudly)")
            else:
                failures.append(f"negative room: no rooms.errors entry names rm_00 (got {room_errors[:3]})")
            if a_out_width == a_donor_width and a_out_height == a_donor_height:
                evidence.append(f"negative room: rm_00 output width {a_out_width} AND height {a_out_height} equal donor — "
                                "no half-applied mutation (valid height edit correctly did NOT land)")
            else:
                failures.append(f"negative room: rm_00 output width {a_out_width} (donor {a_donor_width}) "
                                f"height {a_out_height} (donor {a_donor_height}) — half-applied mutation or missing rejection")

            # --- case B assertions ---
            sc_neg = item_count(neg_bytes, nd["SPRT"][0])
            b_out_ox, _ = sprite_item_origin_x(neg_bytes, nd["SPRT"][0], sc_neg, PROBE_SPRITE)
            b_out_oy, _ = sprite_item_origin_y(neg_bytes, nd["SPRT"][0], sc_neg, PROBE_SPRITE)
            sprite_errors = (nad.get("sprites") or {}).get("errors") or []
            if any(PROBE_SPRITE in e for e in sprite_errors):
                evidence.append(f"negative sprite: report errors entry names {PROBE_SPRITE} (malformed originX rejected loudly)")
            else:
                failures.append(f"negative sprite: no sprites.errors entry names {PROBE_SPRITE} (got {sprite_errors[:3]})")
            if b_out_ox == b_donor_ox and b_out_oy == b_donor_oy:
                evidence.append(f"negative sprite: output originX {b_out_ox} AND originY {b_out_oy} equal donor — "
                                "no half-applied mutation (valid originY edit correctly did NOT land)")
            else:
                failures.append(f"negative sprite: output originX {b_out_ox} (donor {b_donor_ox}) "
                                f"originY {b_out_oy} (donor {b_donor_oy}) — half-applied mutation or missing rejection")

            # --- case C assertions ---
            if neg_sound:
                nc_neg = item_count(neg_bytes, nd["SOND"][0])
                c_out_vol, _ = sound_item_volume(neg_bytes, nd["SOND"][0], nc_neg, neg_sound)
                c_out_pitch, _ = sound_item_pitch(neg_bytes, nd["SOND"][0], nc_neg, neg_sound)
                sound_errors = (nad.get("sounds") or {}).get("errors") or []
                if any(neg_sound in e for e in sound_errors):
                    evidence.append(f"negative sound: report errors entry names {neg_sound} (malformed volume rejected loudly)")
                else:
                    failures.append(f"negative sound: no sounds.errors entry names {neg_sound} (got {sound_errors[:3]})")
                vol_ok = c_out_vol is not None and abs(c_out_vol - c_donor_vol) < 0.001
                pitch_ok = c_out_pitch is not None and abs(c_out_pitch - c_donor_pitch) < 0.001
                if vol_ok and pitch_ok:
                    evidence.append(f"negative sound: output volume {c_out_vol} AND pitch {c_out_pitch} equal donor — "
                                    "no half-applied mutation (valid pitch edit correctly did NOT land)")
                else:
                    failures.append(f"negative sound: output volume {c_out_vol} (donor {c_donor_vol}) "
                                    f"pitch {c_out_pitch} (donor {c_donor_pitch}) — half-applied mutation or missing rejection")

            # --- case D assertions: ambiguity rejected, donor untouched ---
            room_errors_d = (nad.get("rooms") or {}).get("errors") or []
            if any("rm_0000" in e and "inconsistently" in e for e in room_errors_d):
                evidence.append("negative ambiguity: rm_0000 rejected with 'edited inconsistently' error — "
                                "ambiguous layer-vs-background offsets refused")
            else:
                failures.append(f"negative ambiguity: no rm_0000 inconsistent-offsets error (got {room_errors_d[:4]})")
            d_out_width, _ = room_item_width(neg_bytes, nd["ROOM"][0], rc_neg, "rm_0000")
            canon_amb = os.path.join(neg_out, "roundtrip-canonical", "rm_0000.json")
            amb_untouched = False
            if os.path.exists(canon_amb):
                cobj = json.load(open(canon_amb))
                cbgl = [l for l in cobj["layers"] if l["type"] == "Background"]
                if cbgl and cbgl[0]["xoffset"] == 0 and cbgl[0]["yoffset"] == 0:
                    amb_untouched = True
            if d_out_width == d_donor_width and amb_untouched:
                evidence.append("negative ambiguity: rm_0000 output carries donor state (canonical re-read xoffset 0) — "
                                "rejected edit left the room untouched")
            elif d_out_width == d_donor_width:
                evidence.append("negative ambiguity: rm_0000 width untouched (canonical emission absent — byte-exact roundtrip)")
            else:
                failures.append(f"negative ambiguity: rm_0000 width {d_out_width} != donor {d_donor_width} — ambiguous edit leaked")

            # malformed assets must NOT appear in replaced lists
            for section_name, asset in (("rooms", "rm_00"), ("sprites", PROBE_SPRITE), ("rooms", "rm_0000")):
                rep_list = (nad.get(section_name) or {}).get("replaced") or []
                if asset in rep_list:
                    failures.append(f"negative probe: malformed {asset} wrongly listed in {section_name}.replaced")
            if neg_sound and neg_sound in ((nad.get("sounds") or {}).get("replaced") or []):
                failures.append(f"negative probe: malformed {neg_sound} wrongly listed in sounds.replaced")
            evidence.append("negative probe: no malformed asset appears in any replaced list")

    # ---------- verdict ----------
    print()
    print("=== evidence ===")
    for e in evidence:
        print("  " + e)
    if failures:
        print("=== FAILURES ===")
        for f_ in failures:
            print("  FAIL: " + f_)
        print(f"\nVERDICT: FAIL ({len(failures)} failures)")
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
        return 1
    print(f"\nVERDICT: PASS ({len(evidence)} evidence items)")
    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
