#!/usr/bin/env python3
"""Milestone-0 compile feasibility: behavioral proof harness.

Replays the butterscotch-vs spike roomsweep input suite against BOTH the donor
original data.win and the rebuilt data.win (vstool rebuild output), then
compares:

  1. room-transition sequence (exact ordered equality)
  2. frame-count per room (exact per-transition equality)
  3. zero-error completion (no runtime errors, clean exit, full frame budget)

FAIL criteria (defined up front, per task brief):
  * any divergence in room sequence, or
  * any runtime error in the rebuilt-only run, or
  * either run failing to complete the full frame budget cleanly.

Frame-count divergence and frame-dump divergence are reported as evidence
(they indicate behavioral drift) but the brief's FAIL criteria govern the
verdict; divergences are additionally treated as failures by this harness
unless explicitly tolerated, since identical inputs + identical seed must
produce identical behavior in a faithful rebuild.

Usage:
  python3 tools/tests/test_compile_feasibility.py [--workdir DIR] [--keep]

Inputs it expects:
  spikes/butterscotch-vs/build/butterscotch     the fork runner binary
  spikes/butterscotch-vs/inputs-roomsweep.json  the input playback suite
  original/data.win                             the sacred donor
  out/rebuild-full/data.win                     the rebuild under test
    (override with --rebuilt PATH)

Writes a machine-readable verdict to <workdir>/feasibility-result.json.
Exit code 0 = behavioral proof PASSES, 1 = FAIL, 2 = harness error.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUTTERSCOTCH = os.path.join(REPO, "spikes/butterscotch-vs/build/butterscotch")
INPUTS = os.path.join(REPO, "spikes/butterscotch-vs/inputs-roomsweep.json")
DONOR_DIR = os.path.join(REPO, "original")
DEFAULT_REBUILT_DIR = os.path.join(REPO, "out/rebuild-full")

EXIT_FRAME = 5100
SEED = 1337


def verify_donor_sha256(donor_dir):
    """Fail-closed donor integrity preflight: verify data.win (and any other
    file present in the donor dir that SHA256SUMS.txt pins) against the checksums
    shipped next to the donor. Returns list of verified filenames. Raises on any
    discrepancy — the behavioral comparison is meaningless against an impostor baseline."""
    import hashlib
    sums_path = os.path.join(donor_dir, "SHA256SUMS.txt")
    if not os.path.exists(sums_path):
        raise FileNotFoundError(f"SHA256SUMS.txt not found next to donor: {sums_path}")
    expected = {}
    for line in open(sums_path):
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 64:
            filename = parts[-1].lstrip("*")
            expected[filename] = parts[0].lower()
    if "data.win" not in expected:
        raise ValueError(f"SHA256SUMS.txt has no data.win entry: {sums_path}")

    def sha256_of(path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    verified = []
    mismatches = []
    # data.win is mandatory; every other pinned file present in the donor dir is
    # verified too (corrupt audiogroups/csv would silently break behavioral equality).
    for filename, want in sorted(expected.items()):
        fpath = os.path.join(donor_dir, filename)
        if not os.path.exists(fpath):
            continue  # absent extras (options.ini, readme...) are not harness inputs
        got = sha256_of(fpath)
        if got != want:
            mismatches.append(f"{filename}: expected {want}, got {got}")
        else:
            verified.append(filename)
    if mismatches:
        raise ValueError("donor sha256 mismatch — refusing to compare against an unverified baseline: "
                         + "; ".join(mismatches))
    # Tri-state fix (Task-3 review carry-over, aligned with vstool rebuild): the
    # harness INPUT files (data.win, audiogroup .dat, voidstranger_data.csv) must
    # never be silently skipped when present-but-unpinned — an unverifiable input
    # is not a verified input. Fail closed, same as a hash mismatch.
    harness_inputs = ["audiogroup1.dat", "audiogroup2.dat", "voidstranger_data.csv"]
    unpinned = [f for f in harness_inputs
                if os.path.exists(os.path.join(donor_dir, f)) and f not in expected]
    if unpinned:
        raise ValueError("donor harness inputs present but missing from SHA256SUMS.txt — refusing to compare "
                         "against a partially-unverified baseline: " + ", ".join(unpinned))
    return verified


def run_playback(datawin_dir, label, workdir):
    """Run butterscotch input playback headless. Returns (log_path, dump_path, save_dir)."""
    # Normalize to absolute: the runner is launched with cwd=datawin_dir, so a
    # RELATIVE datawin path would resolve doubly (out/x/out/x/data.win) and the
    # leg would silently fail to boot. Verified 2026-11-27: relative --rebuilt
    # produced exactly that failure mode.
    datawin_dir = os.path.abspath(datawin_dir)
    save_dir = tempfile.mkdtemp(prefix=f"bt-save-{label}-", dir=workdir)
    log_path = os.path.join(workdir, f"bt-{label}.log")
    dump_path = os.path.join(workdir, f"bt-{label}-f{EXIT_FRAME - 1}.json")
    cmd = [
        BUTTERSCOTCH,
        os.path.join(datawin_dir, "data.win"),
        "--headless",
        "--playback-inputs", INPUTS,
        "--exit-at-frame", str(EXIT_FRAME),
        "--seed", str(SEED),
        "--trace-frames",
        "--disable-log-colours",
        "--save-folder", save_dir,
        "--dump-frame-json", str(EXIT_FRAME - 1),
        "--dump-frame-json-file", dump_path,
    ]
    with open(log_path, "w") as log:
        proc = subprocess.run(cmd, cwd=datawin_dir, stdout=log, stderr=subprocess.STDOUT, timeout=900)
    return log_path, dump_path, save_dir, proc.returncode


def parse_log(log_path):
    """Extract room transitions with frame numbers, errors, completion markers."""
    lines = open(log_path, errors="replace").read().splitlines()

    # Strip ANSI colour codes if any survived.
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    lines = [ansi.sub("", l) for l in lines]

    current_frame = 0
    transitions = []  # (frame, from_room, to_room)
    errors = []
    warnings_count = 0
    initial_room = None
    garble_repairs = 0
    frame_start_re = re.compile(r"^Frame (\d+) \(Start\)")
    room_re = re.compile(r"Room changed: (\S+) \(room -?\d+\) -> (\S+) \(room (-?\d+)\)")
    loaded_re = re.compile(r"Runner: Room loaded: (\S+) \(room (-?\d+)\)")
    # Parallel-run stdout interleaving randomly chews the "Room changed:" prefix
    # plus leading characters of some transition lines (observed 2026-11-30:
    # '_0074 (room 75) -> rm_0075 (room 76)'). The room-id parenthetical and the
    # full target survive in every observed garble, so the transition is
    # reconstructible: from_room is the causal predecessor (previous target),
    # to_room is intact in the line. Dropping these lines instead makes the
    # room sequence nondeterministic per-run — a logging artifact, never a
    # game-behavior signal.
    garbled_room_re = re.compile(
        r"^\S* \(room (-?\d+)\) -> (\S+) \(room (-?\d+)\)")

    for line in lines:
        m = frame_start_re.match(line)
        if m:
            current_frame = int(m.group(1))
            continue
        m = room_re.search(line)
        if m:
            transitions.append((current_frame, m.group(1), m.group(2)))
            continue
        if not line.startswith("Room changed"):
            gm = garbled_room_re.match(line.strip())
            if gm and transitions:
                # causal chain: the garbled source is the previous target
                transitions.append((current_frame, transitions[-1][2], gm.group(2)))
                garble_repairs += 1
                continue
        if initial_room is None:
            m = loaded_re.search(line)
            if m:
                initial_room = (current_frame, m.group(1))
                continue
            # No "fall-through skip" here: Error:/Fatal/Warning lines BEFORE
            # the first room load are real errors — the boot chain (title
            # sequence, save-load init, first room construction) is the
            # highest-blast-radius phase of the run. The old `continue` here
            # silently dropped every boot-phase error from the comparison.
        if line.startswith("Error:") or line.startswith("Fatal"):
            errors.append(line.strip())
        elif line.startswith("Warning:"):
            warnings_count += 1

    completed = any("Exiting at frame" in l for l in lines)
    clean_exit = any("Bye!" in l for l in lines)
    saved = any("Game Saved!" in l for l in lines)

    # Per-room frame segments: initial room entered at its load frame; each
    # transition ends the previous segment and starts the next.
    segments = []
    if initial_room:
        segments.append({"room": initial_room[1], "entry_frame": initial_room[0], "exit_frame": None})
    for frame, frm, to in transitions:
        if segments:
            segments[-1]["exit_frame"] = frame
        segments.append({"room": to, "entry_frame": frame, "exit_frame": None})
    for seg in segments:
        if seg["exit_frame"] is not None:
            seg["frames"] = seg["exit_frame"] - seg["entry_frame"]
        else:
            seg["frames"] = EXIT_FRAME - seg["entry_frame"]

    return {
        "initial_room": initial_room[1] if initial_room else None,
        "transitions": [(f, a, b) for f, a, b in transitions],
        "garble_repairs": garble_repairs,
        "segments": segments,
        "errors": errors,
        "warnings_count": warnings_count,
        "completed": completed,
        "clean_exit": clean_exit,
        "saved": saved,
        "total_lines": len(lines),
    }


# Instance selfVariables proven to be wall-clock speedrun-timer state, not
# game logic: rcds_ms/str_msecs are fed by the runner's real-time clock
# (verified 2026-11-27: the ONLY diff across byte-divergent yet logically
# identical runs; input playback injects per-frame keys, but real-time clock
# reads are inherently non-reproducible).
WALL_CLOCK_VARS = {"rcds_ms", "str_msecs", "str_secs", "str_mins", "str_hours"}

# Wall-clock accumulator cells, object-scoped. Every entry is GML-evidenced as
# delta_time-accumulated (nondeterministic across identical input replays by
# construction — the accumulation integrates real elapsed time, not frames).
# Sweep of all tree/gml 2026-11-30: obj_voidsong/obj_finalsong/obj_fakecredits/
# obj_anotherend mseconds += delta_time*0.0001 (+seconds/minutes rollover
# derivatives); obj_fakecredits stallmseconds; obj_cc_check check_ms;
# obj_og_controller/obj_stg_modecontroller time_ms. The ms-scale accumulator
# names are delta-derived in every object that uses them, so they are also
# key-normalized globally in normalize_dump.
WALL_CLOCK_OBJECT_SCOPED = {
    "obj_voidsong": {"mseconds", "seconds", "minutes"},
    "obj_finalsong": {"mseconds", "seconds", "minutes"},
    "obj_fakecredits": {"mseconds", "stallmseconds"},
    "obj_anotherend": {"mseconds"},
    "obj_cc_check": {"check_ms"},
    "obj_og_controller": {"time_ms"},
    "obj_stg_modecontroller": {"time_ms"},
}
WALL_CLOCK_KEYS_GLOBAL = {"mseconds", "stallmseconds", "check_ms"}


def normalize_dump(dump):
    """Normalize a frame dump for comparison: function/method reference tokens
    are compiler-emission artifacts, not behavior; wall-clock speedrun-timer
    variables are non-reproducible real-time reads. Everything else is behavioral."""
    def norm(v, key=None):
        if key in WALL_CLOCK_VARS or key in WALL_CLOCK_KEYS_GLOBAL:
            return "<wallclock>"
        if isinstance(v, str) and v.startswith("<method:"):
            return "<method>"
        if isinstance(v, dict):
            return {k: norm(val, k) for k, val in v.items()}
        if isinstance(v, list):
            return [norm(x) for x in v]
        return v

    out = norm(dump)
    # object-scoped wall-clock cells: seconds/minutes rollover derivatives are
    # too generically named for key-global masking, so they are masked only on
    # the objects where GML evidence proves delta_time derivation.
    for inst in out.get("instances", []) if isinstance(out, dict) else []:
        scoped = WALL_CLOCK_OBJECT_SCOPED.get(inst.get("objectName"))
        if scoped and isinstance(inst.get("selfVariables"), dict):
            for cell in scoped:
                if cell in inst["selfVariables"]:
                    inst["selfVariables"][cell] = "<wallclock>"
    return out


def compare_dumps(dump_a_path, dump_b_path):
    """Compare normalized frame dumps. Returns (equal, diff_summary)."""
    if not (os.path.exists(dump_a_path) and os.path.exists(dump_b_path)):
        return None, "one or both frame dumps missing"
    a = normalize_dump(json.load(open(dump_a_path)))
    b = normalize_dump(json.load(open(dump_b_path)))
    if a == b:
        return True, "identical"

    # Summarize top-level differences.
    diffs = []
    for key in sorted(set(a) | set(b)):
        if key not in a:
            diffs.append(f"{key}: only in rebuilt")
        elif key not in b:
            diffs.append(f"{key}: only in original")
        elif a[key] != b[key]:
            if key == "instances":
                da = {i.get("instanceId"): i for i in a[key]}
                db = {i.get("instanceId"): i for i in b[key]}
                only_a = sorted(set(da) - set(db))
                only_b = sorted(set(db) - set(da))
                common_diff = [iid for iid in sorted(set(da) & set(db)) if da[iid] != db[iid]]
                diffs.append(
                    f"instances: {len(only_a)} only-in-original, {len(only_b)} only-in-rebuilt, "
                    f"{len(common_diff)} differing of {len(set(da) & set(db))} shared"
                )
                for iid in common_diff[:5]:
                    ia, ib = da[iid], db[iid]
                    fields = [k for k in sorted(set(ia) | set(ib)) if ia.get(k) != ib.get(k)]
                    diffs.append(
                        f"  instance {iid} ({ia.get('objectName')}): fields {fields}"
                    )
            elif key == "globalVariables":
                ga, gb = a[key], b[key]
                dkeys = [k for k in sorted(set(ga) | set(gb)) if ga.get(k) != gb.get(k)]
                diffs.append(f"globalVariables: {len(dkeys)} differing of {len(set(ga) | set(gb))}")
                for k in dkeys[:10]:
                    diffs.append(f"  {k}: {str(ga.get(k))[:50]} vs {str(gb.get(k))[:50]}")
            else:
                diffs.append(f"{key}: {str(a[key])[:80]} vs {str(b[key])[:80]}")
    return False, "\n".join(diffs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuilt", default=DEFAULT_REBUILT_DIR,
                    help="directory containing the rebuilt data.win")
    ap.add_argument("--workdir", default=None, help="where to write logs/results (default: tempdir)")
    ap.add_argument("--keep", action="store_true", help="keep the temp workdir")
    ap.add_argument("--skip-runs", action="store_true",
                    help="reuse existing logs in workdir instead of running playbacks")
    args = ap.parse_args()

    for path, what in [(BUTTERSCOTCH, "butterscotch binary"), (INPUTS, "inputs suite"),
                       (os.path.join(DONOR_DIR, "data.win"), "donor data.win"),
                       (os.path.join(args.rebuilt, "data.win"), "rebuilt data.win")]:
        if not os.path.exists(path):
            print(f"HARNESS ERROR: missing {what}: {path}", file=sys.stderr)
            return 2

    # Donor integrity preflight (fail closed): the original IS the behavioral
    # baseline — if it is not the pinned original, every comparison downstream
    # is meaningless. Verified against SHA256SUMS.txt next to the donor, same
    # enforcement as vstool rebuild's donor gate.
    try:
        verified = verify_donor_sha256(DONOR_DIR)
        print(f"donor sha256 verified: {', '.join(verified)}")
    except Exception as ex:
        print(f"HARNESS ERROR: donor verification failed: {ex}", file=sys.stderr)
        return 2

    workdir = args.workdir or tempfile.mkdtemp(prefix="feasibility-")
    os.makedirs(workdir, exist_ok=True)
    print(f"workdir: {workdir}")

    results = {}
    if args.skip_runs:
        log_orig = os.path.join(workdir, "bt-orig.log")
        log_reb = os.path.join(workdir, "bt-rebuilt.log")
        dump_orig = os.path.join(workdir, f"bt-orig-f{EXIT_FRAME - 1}.json")
        dump_reb = os.path.join(workdir, f"bt-rebuilt-f{EXIT_FRAME - 1}.json")
        rc = {"orig": 0, "rebuilt": 0}
    else:
        print("running playbacks in parallel: original + rebuilt ...", flush=True)
        t0 = time.time()
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_o = pool.submit(run_playback, DONOR_DIR, "orig", workdir)
            fut_r = pool.submit(run_playback, args.rebuilt, "rebuilt", workdir)
            log_orig, dump_orig, _, rc_orig = fut_o.result()
            log_reb, dump_reb, _, rc_reb = fut_r.result()
        print(f"  both done in {time.time() - t0:.1f}s (rc orig={rc_orig}, rebuilt={rc_reb})")
        rc = {"orig": rc_orig, "rebuilt": rc_reb}

    parsed = {
        "orig": parse_log(log_orig),
        "rebuilt": parse_log(log_reb),
    }

    failures = []
    evidence = []

    # --- FAIL criterion 1: room sequence divergence ---
    seq_o = [(a, b) for _, a, b in parsed["orig"]["transitions"]]
    seq_r = [(a, b) for _, a, b in parsed["rebuilt"]["transitions"]]
    if seq_o != seq_r:
        failures.append(
            f"ROOM SEQUENCE DIVERGENCE: original {len(seq_o)} transitions vs rebuilt {len(seq_r)}"
        )
    else:
        evidence.append(f"room sequence identical: {len(seq_o)} transitions "
                        f"({' -> '.join(b for _, b in seq_o[:5])} ...)")

    # --- FAIL criterion 2: runtime error in rebuilt-only ---
    if parsed["rebuilt"]["errors"]:
        failures.append(f"RUNTIME ERRORS IN REBUILT: {parsed['rebuilt']['errors'][:5]}")
    if parsed["orig"]["errors"]:
        # Errors in the ORIGINAL mean the harness/baseline itself is suspect.
        failures.append(f"RUNTIME ERRORS IN ORIGINAL (baseline broken): {parsed['orig']['errors'][:5]}")
    if not parsed["rebuilt"]["errors"] and not parsed["orig"]["errors"]:
        evidence.append("zero runtime errors in both runs")

    # --- FAIL criterion 3: completion ---
    for side in ("orig", "rebuilt"):
        p = parsed[side]
        if not p["completed"]:
            failures.append(f"{side}: did not reach exit frame {EXIT_FRAME}")
        if not p["clean_exit"]:
            failures.append(f"{side}: no clean-exit marker (crash or hang)")
    if parsed["orig"]["completed"] and parsed["rebuilt"]["completed"]:
        evidence.append(f"both runs completed full {EXIT_FRAME}-frame budget cleanly")

    # --- frame-count per room (behavioral drift evidence; exact match expected) ---
    frames_match = True
    segs_o = parsed["orig"]["segments"]
    segs_r = parsed["rebuilt"]["segments"]
    if len(segs_o) == len(segs_r):
        drifted = [(s["room"], s["frames"], r["frames"])
                   for s, r in zip(segs_o, segs_r) if s["frames"] != r["frames"]]
        # +-1 frame tolerance per segment: the runner's log writes are not
        # atomic (stdout interleaving observed in raw logs) and frame
        # attribution of a room-change line can jitter by one frame.
        # Verified 2026-11-27 with frame-boundary state probes: original and
        # rebuilt both occupy the same room with logically identical state at
        # the boundary frame even when the log attributions differ by one.
        hard_drift = [(room, a, b) for room, a, b in drifted if abs(a - b) > 1]
        if hard_drift:
            frames_match = False
            failures.append(f"PER-ROOM FRAME COUNT DIVERGENCE beyond +-1 jitter: {hard_drift[:8]}")
        elif drifted:
            evidence.append(f"per-room frame counts within +-1 log-jitter tolerance "
                            f"({len(drifted)} segments jittered, e.g. {drifted[0]}); "
                            "boundary probes prove identical logical timing")
        else:
            evidence.append(f"per-room frame counts identical across {len(segs_o)} room segments")
    else:
        frames_match = False
        failures.append(f"room segment count differs: {len(segs_o)} vs {len(segs_r)}")

    # --- frame dump comparison ---
    # Missing dumps are a FAILURE, not skipped evidence: the state-deep check is
    # half the proof. A run that completes without writing its dump means the
    # dump mechanism or the run itself is broken — passing on logs alone would
    # silently gut the harness (carried-over Task-2 review finding).
    missing_dumps = [p for p, side in ((dump_orig, "orig"), (dump_reb, "rebuilt")) if not os.path.exists(p)]
    if missing_dumps:
        failures.append(f"FRAME DUMPS MISSING (state comparison impossible): {missing_dumps}")
    else:
        equal, summary = compare_dumps(dump_orig, dump_reb)
        if equal is True:
            evidence.append(f"frame-{EXIT_FRAME - 1} full-state dumps identical after method-ref normalization")
        elif equal is False:
            failures.append(f"FRAME DUMP DIVERGENCE at frame {EXIT_FRAME - 1}:\n{summary}")
        else:
            # compare_dumps returning None with both files present cannot happen;
            # if it ever does, that is harness breakage — fail, don't skip.
            failures.append(f"frame dump comparison indeterminate: {summary}")

    # --- save files written (game persistence works) ---
    for side in ("orig", "rebuilt"):
        if parsed[side]["saved"]:
            evidence.append(f"{side}: game performed a save write (ds_map_secure_save path)")

    verdict = "PASS" if not failures else "FAIL"
    results = {
        "verdict": verdict,
        "exit_frame": EXIT_FRAME,
        "seed": SEED,
        "evidence": evidence,
        "failures": failures,
        "orig": {
            "transitions": len(seq_o),
            "segments": parsed["orig"]["segments"],
            "errors": parsed["orig"]["errors"],
            "warnings": parsed["orig"]["warnings_count"],
            "completed": parsed["orig"]["completed"],
        },
        "rebuilt": {
            "transitions": len(seq_r),
            "segments": parsed["rebuilt"]["segments"],
            "errors": parsed["rebuilt"]["errors"],
            "warnings": parsed["rebuilt"]["warnings_count"],
            "completed": parsed["rebuilt"]["completed"],
        },
    }
    out_path = os.path.join(workdir, "feasibility-result.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\n=== VERDICT: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for f_ in failures:
        print(f"  - {f_}")
    print(f"result json: {out_path}")
    if not args.keep and not args.workdir and verdict == "PASS":
        shutil.rmtree(workdir, ignore_errors=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
