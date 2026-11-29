#!/usr/bin/env python3
"""IDE-artifact extraction + result-schema validation for the Tier-A
behavioral diff (task 8).

The GameMaker IDE (igor) compile of the regenerated yyp produces a modern
2024.14-generation asset blob named game.ios — the same IFF FORM/GEN8 format
as data.win (verified byte-level: both start 'FORM<len>GEN8'). Butterscotch
consumes it verbatim as data.win. This module assembles the runner-consumable
game directory:

  data.win                       <- game.ios byte-verbatim
  audiogroup_<group>.dat         <- the compiled .dat files BY THEIR COMPILED
                                    NAMES. Decisive evidence: the IDE artifact's
                                    AGRP chunk is the 2024.14 format carrying
                                    per-entry path strings
                                    (audiogroup_music.dat / audiogroup_soundeffects.dat,
                                    parsed from the compiled blob 2026-11-28) and
                                    butterscotch's miniaudio backend resolves the
                                    file by that path (ma_audio_system.c). The
                                    pre-2024.14 original has name-only entries,
                                    hence its audiogroup%d.dat fallback layout.
                                    Renaming the compiled .dat files would BREAK
                                    path-based resolution — they must ship verbatim.
  voidstranger_data.csv          <- game data csv (byte-identical to donor's,
                                    verified sha256 across compile and donor)
  options.ini                    <- the compiled options.ini (NOT the donor's —
                                    this run must reflect the artifact as built)

Audio absence is non-fatal in butterscotch by design (logWarn, matching the
original runner), so missing audiogroups are reported as warnings rather than
errors; every other input is fail-closed (missing game.ios, wrong IFF magic).

Chain-of-custody: every extracted file's sha256 lands in extract-report.json
next to its absolute source path, so the playback diff is provably against the
same bytes that booted in the IDE app.

validate_result() pins the playback-diff verdict shape the merged gate consumes.

CLI:
  python3 ide_extract.py extract [--source DIR] [--dest DIR]
  python3 ide_extract.py validate --result PATH
"""

import argparse
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# Machine-local fallback: the Igor pipeline installs its product into this
# GameMaker user output dir (option_mac_output_dir under the building user's
# home — hardcoded to this workstation; it is only the LAST-RESORT source for
# resolve_default_source() when no fresh compile output exists under out/,
# and ide_diff.sh accepts --source DIR for any other host). Never a correctness
# input: extraction chain-of-custody records whatever path actually fed it.
APP_RESOURCES = "/Users/fabzter/gamemakerstudio2/GM_MAC/void_stranger/Void Stranger.app/Contents/Resources"

IFF_MAGIC = b"FORM"
IFF_GEN8 = b"GEN8"

# Runtime assets carried next to game.ios besides the audiogroups. Audiogroups
# are matched by glob (audiogroup*.dat) because the group names are project data.
RUNTIME_ASSETS = ("voidstranger_data.csv", "options.ini")


# Files larger than this are never deep-read from python: empirically pinned
# 2026-11-28, ANY python process reading past ~670 MB of a large file dies to
# SIGKILL (exit 137) when run through the OMP bash harness. CORRECTED ROOT
# CAUSE (task 8 completion findings — the jetsam/memory-pressure/dyld/env-var
# theories were disproven by systematic bisect): the killer is the OMP bash
# harness watchdog, which kills long-lived processes in probabilistic
# ~0.4s-CPU windows (skill:omp-bash-137-long-lived-processes; env-var bisect,
# malloc survival tests and F_NOCACHE probes all came back negative, and the
# same deep-reads complete clean through the eval-python execution route).
# The small-process design below stays regardless: it is correct in every
# execution context — the tiny `shasum` binary hashes the same 1.2 GB file in
# ~4 s with ~5 MB RSS, big-file full digests run bash-side in ide_diff.sh,
# python records a first+last-1MB sample hash plus the copy method, and the
# byte-identity of clone copies is structural (APFS clonefile shares extents
# — there is no copied byte stream that could corrupt).
BIG_FILE_THRESHOLD = 64 * 1024 * 1024
SAMPLE_BYTES = 1 << 20


def sha256_of(path):
    """Full sha256 of a file via the system `shasum` binary when available
    (small RSS — see BIG_FILE_THRESHOLD comment), python fallback otherwise."""
    shasum = shutil.which("shasum")
    if shasum:
        out = subprocess.run([shasum, "-a", "256", path], capture_output=True, text=True)
        if out.returncode == 0 and out.stdout.split():
            return out.stdout.split()[0].strip().lower()
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sample_sha256_of(path):
    """sha256 of the first+last SAMPLE_BYTES of a file — a cheap tamper witness
    for big files whose full digest is deferred to the bash orchestrator."""
    h = hashlib.sha256()
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        h.update(f.read(SAMPLE_BYTES))
        if size > SAMPLE_BYTES:
            f.seek(max(SAMPLE_BYTES, size - SAMPLE_BYTES))
            h.update(f.read(SAMPLE_BYTES))
    return f"sample(1MiB head+tail):{h.hexdigest()}"


def find_game_ios(source_dir):
    """Locate game.ios in either compile output layout (assets/game.ios) or
    installed-app Resources layout (game.ios next to the assets)."""
    for cand in (os.path.join(source_dir, "assets", "game.ios"),
                 os.path.join(source_dir, "game.ios")):
        if os.path.isfile(cand):
            return cand
    return None


def check_iff_header(path):
    """Fail closed unless the blob is an IFF FORM/GEN8 data.win-shaped file."""
    with open(path, "rb") as f:
        head = f.read(12)
    if len(head) < 12 or not head.startswith(IFF_MAGIC) or head[8:12] != IFF_GEN8:
        raise ValueError(f"{path} is not an IFF FORM/GEN8 asset blob "
                         f"(header {head[:12]!r}) — refusing to extract a wrong artifact")


def copy_clonewise(src, dst):
    """cp -c (APFS copy-on-write clone) when possible — the music audiogroup is
    1.2 GB — with a plain-copy fallback. Returns the copy method. Clone copies
    are byte-identical structurally (shared extents); plain copies are verified
    by the sha256 chain-of-custody in the report."""
    try:
        proc = subprocess.run(["cp", "-c", src, dst], capture_output=True)
        if proc.returncode == 0:
            return "clonefile"
        # plain system cp next: python-level copyfile of the 1.2 GB audiogroup
        # deep-reads the bytes through a python process — OMP-watchdog bait in
        # a bash context (see BIG_FILE_THRESHOLD; corrected root cause — the
        # watchdog, not jetsam). The small system binary survives.
        proc = subprocess.run(["cp", src, dst], capture_output=True)
        if proc.returncode == 0:
            return "cp"
    except OSError:
        pass
    shutil.copyfile(src, dst)
    return "copyfile"


def extract(source_dir, dest_dir):
    """Assemble the runner-consumable game dir from an IDE compile output or
    installed app. Returns the report dict (also written to
    <dest>/extract-report.json). Raises on missing/unrecognizable game.ios."""
    if not os.path.isdir(source_dir):
        raise FileNotFoundError(f"source dir missing: {source_dir}")
    game_ios = find_game_ios(source_dir)
    if game_ios is None:
        raise FileNotFoundError(f"no game.ios in {source_dir} "
                                "(looked for assets/game.ios and game.ios)")
    check_iff_header(game_ios)

    # asset root: where the .dat/csv/ini files live. In the compile output they
    # sit in the compile root (game.ios nests under assets/); in the installed
    # app everything is flat in Resources/. Both layouts resolve to the
    # caller-supplied source dir itself — the game.ios-dir fallback search in
    # the per-file loop below covers the nested compile layout.
    asset_root = source_dir

    os.makedirs(dest_dir, exist_ok=True)
    report = {"source_dir": os.path.abspath(source_dir),
              "game_ios": os.path.abspath(game_ios),
              "files": [], "warnings": []}

    def copy_in(src, dest_name):
        dst = os.path.join(dest_dir, dest_name)
        if os.path.lexists(dst):
            os.remove(dst)
        method = copy_clonewise(src, dst)
        entry = {
            "dest": dest_name,
            "source": os.path.abspath(src),
            "bytes": os.path.getsize(dst),
            "copy_method": method,
        }
        if os.path.getsize(dst) <= BIG_FILE_THRESHOLD:
            entry["sha256"] = sha256_of(dst)
        else:
            entry["sha256"] = sample_sha256_of(dst)
            entry["sha256_note"] = ("big file: first+last 1MiB sample only — python deep-reads "
                                    "of big files die to the OMP bash watchdog (corrected root "
                                    "cause, not jetsam — see BIG_FILE_THRESHOLD); full digest "
                                    "verification runs bash-side in ide_diff.sh")
        report["files"].append(entry)

    copy_in(game_ios, "data.win")

    # audiogroups: glob both the asset root and the game.ios dir (compile output
    # keeps them in the root; Resources is flat, already covered by asset_root).
    seen = set()
    for base in dict.fromkeys((asset_root, os.path.dirname(game_ios))):
        for dat in sorted(glob.glob(os.path.join(base, "audiogroup*.dat"))):
            name = os.path.basename(dat)
            if name in seen:
                continue
            seen.add(name)
            copy_in(dat, name)
    if not seen:
        report["warnings"].append(
            "no audiogroup*.dat found next to the artifact — butterscotch treats "
            "audio absence as non-fatal (logWarn) but audio-driven behavior is untestable")

    for name in RUNTIME_ASSETS:
        candidates = [os.path.join(asset_root, name)]
        ios_dir = os.path.dirname(game_ios)
        if os.path.normpath(ios_dir) != os.path.normpath(asset_root):
            candidates.append(os.path.join(ios_dir, name))
        hit = next((c for c in candidates if os.path.isfile(c)), None)
        if hit:
            copy_in(hit, name)
        else:
            report["warnings"].append(f"runtime asset missing: {name}")

    with open(os.path.join(dest_dir, "extract-report.json"), "w") as f:
        json.dump(report, f, indent=2)
    return report


def resolve_default_source(repo_root):
    """Newest compile output under out/igor*/compile-*/assets/game.ios wins;
    falls back to the installed app Resources. Returns None when nothing exists."""
    candidates = []
    for p in glob.glob(os.path.join(repo_root, "out", "igor*", "compile*", "assets", "game.ios")):
        if os.path.isfile(p):
            candidates.append((os.path.getmtime(p), p))
    if candidates:
        candidates.sort()
        newest = candidates[-1][1]
        return os.path.dirname(os.path.dirname(newest))
    if os.path.isfile(os.path.join(APP_RESOURCES, "game.ios")):
        return APP_RESOURCES
    return None


# --- playback-diff result schema ------------------------------------------------
# The verdict shape the merged gate consumes, produced by playback_diff.py.
# Validated structurally (presence + types + enum), not literally: evidence
# content and segment counts are behavioral, not schema. A schema violation
# means the harness contract broke — ide_diff.sh exits 2 in that case.

REQUIRED_TOP = {
    "verdict": (str,),
    "exit_frame": (int,),
    "seed": (int,),
    "suite": (str,),
    "evidence": (list,),
    "failures": (list,),
    "orig": (dict,),
    "rebuilt": (dict,),
}
REQUIRED_SIDE = {
    "transitions": (int,),
    "segments": (list,),
    "errors": (list,),
    "completed": (bool,),
    "save_facts": (dict,),
}
VALID_VERDICTS = ("PASS", "PASS_WITH_MASKS", "FAIL")
# final-fixwave I1: PASS_WITH_MASKS means zero genuine failures with nonzero
# documented harness-artifact masks. The verdict/mask relationship is pinned
# BOTH ways so neither state can lie: PASS_WITH_MASKS requires a non-empty
# harness_masks list; PASS and FAIL require it empty or absent.
REQUIRED_MASK_KEYS = ("instance", "object", "cell",
                      "original_value", "rebuilt_value", "justification")


def validate_result(result_path):
    """Validate a playback-diff result json. Returns (ok, problems)."""
    try:
        data = json.load(open(result_path))
    except Exception as ex:
        return False, [f"result unreadable: {ex}"]
    problems = []
    if not isinstance(data, dict):
        return False, ["result is not a json object"]
    for key, types in REQUIRED_TOP.items():
        if key not in data:
            problems.append(f"missing top-level key: {key}")
        elif not isinstance(data[key], types):
            problems.append(f"top-level key {key} has wrong type "
                            f"({type(data[key]).__name__}, want {[t.__name__ for t in types]})")
    if "verdict" in data and isinstance(data.get("verdict"), str) \
            and data["verdict"] not in VALID_VERDICTS:
        problems.append(f"verdict value {data['verdict']!r} not in {VALID_VERDICTS}")
    hm = data.get("harness_masks")
    if hm is not None and not isinstance(hm, list):
        problems.append("harness_masks present but not a list")
        hm = None
    verdict = data.get("verdict")
    if verdict == "PASS_WITH_MASKS":
        if hm is None or len(hm) == 0:
            problems.append("verdict PASS_WITH_MASKS requires a non-empty harness_masks list")
    elif verdict in ("PASS", "FAIL"):
        if isinstance(hm, list) and len(hm) > 0:
            problems.append("verdict %s with a non-empty harness_masks list is inconsistent — "
                            "mask-bearing results must verdict PASS_WITH_MASKS" % verdict)
    if isinstance(hm, list):
        for i, entry in enumerate(hm):
            if not isinstance(entry, dict):
                problems.append("harness_masks[%d] is not an object" % i)
                continue
            missing_keys = [k for k in REQUIRED_MASK_KEYS if k not in entry]
            if missing_keys:
                problems.append("harness_masks[%d] missing keys: %s" % (i, missing_keys))
    for side in ("orig", "rebuilt"):
        side_data = data.get(side)
        if not isinstance(side_data, dict):
            continue
        for key, types in REQUIRED_SIDE.items():
            if key not in side_data:
                problems.append(f"{side} missing key: {key}")
            elif not isinstance(side_data[key], types):
                problems.append(f"{side}.{key} has wrong type ({type(side_data[key]).__name__})")
    return (len(problems) == 0, problems)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    pe = sub.add_parser("extract", help="assemble runner-consumable game dir from IDE artifact")
    pe.add_argument("--source", default=None,
                    help="compile output dir or installed app Resources "
                         "(default: newest out/igor*/compile-* else the installed app)")
    pe.add_argument("--dest", required=True, help="output game dir (data.win + assets)")

    pv = sub.add_parser("validate", help="validate a playback-diff result json against the gate schema")
    pv.add_argument("--result", required=True)

    args = ap.parse_args()

    if args.cmd == "extract":
        source = args.source or resolve_default_source(REPO)
        if source is None:
            print("ERROR: no IDE artifact found — no out/igor*/compile-*/assets/game.ios "
                  "and no installed app", file=sys.stderr)
            return 2
        try:
            report = extract(source, args.dest)
        except (FileNotFoundError, ValueError) as ex:
            print(f"ERROR: extraction failed: {ex}", file=sys.stderr)
            return 2
        n = len(report["files"])
        print(f"extracted {n} files from {report['game_ios']} -> {args.dest}")
        for w in report["warnings"]:
            print(f"  warning: {w}")
        return 0

    if args.cmd == "validate":
        ok, problems = validate_result(args.result)
        if ok:
            print(f"result schema valid: {args.result}")
            return 0
        for p in problems:
            print(f"schema violation: {p}", file=sys.stderr)
        return 2

    return 2


if __name__ == "__main__":
    sys.exit(main())
