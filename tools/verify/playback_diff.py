#!/usr/bin/env python3
"""Differential playback verifier — the core comparison stage of the regression gate.

Replays tools/verify/playback_suite.json against BOTH the donor original data.win
and a rebuilt data.win, then compares:

  1. room-transition sequence (exact ordered equality)                        — FAIL
  2. zero runtime errors in either run                                        — FAIL
  3. clean completion of the full frame budget in both runs                   — FAIL
  4. per-room frame counts (+-1 stdout-interleaving jitter tolerance)         — FAIL beyond +-1
  5. end-of-suite full-state frame dumps (method-ref + wall-clock normalized) — FAIL
  6. save-write-verify cycle: both runs must write a structurally valid
     save.vs (+ backups); orig-vs-rebuilt INI bytes compared with the volatile
     wall-clock playtime cell masked                                         — FAIL

This module reuses the proven comparison primitives of the milestone-0 harness
(tools/tests/test_compile_feasibility.py) by import — same normalization, same
donor sha256 preflight — and extends it with the save comparison.

Usage:
  python3 tools/verify/playback_diff.py --original DIR --rebuilt DIR --out DIR
          [--suite PATH]

Exit 0 = identical behavior, 1 = divergence, 2 = harness error.
Writes <out>/playback-diff-result.json.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
import test_compile_feasibility as base  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_SUITE = os.path.join(REPO, "tools/verify/playback_suite.json")

# Wall-clock volatile cells, empirically pinned 2026-11-28 by running the SAME
# binary with the SAME inputs four times and unioning every byte that EVER
# differs (out/verify-probe/ctrl-v-*): three accumulator/timer cells in the
# hex-encoded save payloads flip run-to-run even with identical behavior
# (frame dumps of the same runs compare identical after normalization):
#   Player Info hex [180,196): the playtime accumulator double (~95s at frame
#     5800 — seconds-resolution wall clock)
#   Player Info hex [726,740): a coarse timer accumulator trailing bytes
#     (ms-resolution: even frame-identical runs land on different quantized
#     values; note a NEIGHBORING timer cell just before it is input-
#     deterministic and stays unmasked)
#   Rcrds hex [182,194): ds_rcrds[1] — a wall-clock counter that was 10 vs 11
#     across frame-identical same-binary runs
# Everything else in the save — including push counters in the same Player Info
# grid — is input-deterministic and compared exactly. Masking is per-key,
# per-hex-window; a behavioral diff anywhere else still fails the gate.
VOLATILE_MASKS = {
    # Wall-clock volatile cells, pinned empirically (see docs/verification-loop.md):
    #   Player Info [180,196)  playtime accumulator double
    #   Player Info [200,208)  persisted whole-seconds playtime scalar — co-varies exactly
    #                          with obj_inventory str_secs (4/5 divergence under CPU
    #                          contention; consistent across all five identical-input
    #                          control pairs incl. playtimes differing by 14s)
    #   Player Info [726,740)  coarse ms timer cell
    #   Rcrds      [182,194)   ds_rcrds[1] wall-clock counter (10 vs 11 across
    #                          frame-identical control runs)
    "Player Info": [(180, 196), (200, 208), (726, 740)],
    "Rcrds": [(182, 194)],
}


def strip_meta(suite_path, workdir):
    """Write a runner-consumable copy of the suite (numeric frame keys only).
    Returns (runner_path, meta dict)."""
    suite = json.load(open(suite_path))
    meta = suite.get("_meta", {})
    runner = {k: v for k, v in suite.items() if k != "_meta"}
    runner_path = os.path.join(workdir, "suite-runner-inputs.json")
    with open(runner_path, "w") as f:
        json.dump(runner, f)
    return runner_path, meta


def run_playback(datawin_dir, label, workdir, inputs, exit_frame, dump_frame, seed):
    """Run butterscotch input playback headless (absolute-path safe)."""
    datawin_dir = os.path.abspath(datawin_dir)
    save_dir = tempfile.mkdtemp(prefix=f"bt-save-{label}-", dir=workdir)
    log_path = os.path.join(workdir, f"bt-{label}.log")
    dump_path = os.path.join(workdir, f"bt-{label}-f{dump_frame}.json")
    cmd = [
        base.BUTTERSCOTCH,
        os.path.join(datawin_dir, "data.win"),
        "--headless",
        "--playback-inputs", inputs,
        "--exit-at-frame", str(exit_frame),
        "--seed", str(seed),
        "--trace-frames",
        "--disable-log-colours",
        "--save-folder", save_dir,
        "--dump-frame-json", str(dump_frame),
        "--dump-frame-json-file", dump_path,
    ]
    with open(log_path, "w") as log:
        proc = subprocess.run(cmd, cwd=datawin_dir, stdout=log,
                      stderr=subprocess.STDOUT, timeout=900)
    return log_path, dump_path, save_dir, proc.returncode


def parse_ini(path):
    """Minimal INI parse sufficient for save.vs verification."""
    sections = {}
    current = None
    for raw in open(path, encoding="utf-8", errors="replace"):
        line = raw.rstrip("\n")
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections[current] = {}
        elif "=" in line and current is not None:
            key, _, val = line.partition("=")
            val = val.strip()
            if len(val) >= 2 and val.startswith('"') and val.endswith('"'):
                val = val[1:-1]
            sections[current][key.strip()] = val
    return sections


def mask_volatile(ini_text):
    """Zero the empirically-pinned wall-clock volatile hex windows in save.vs."""
    out = []
    for line in ini_text.splitlines(keepends=True):
        key, sep, _ = line.partition("=")
        if sep and key in VOLATILE_MASKS and '"' in line:
            head, rest = line.split('"', 1)
            payload, tail = rest.rsplit('"', 1)
            chars = list(payload)
            for lo, hi in VOLATILE_MASKS[key]:
                for i in range(lo, min(hi, len(chars))):
                    chars[i] = "0"
            line = head + '"' + "".join(chars) + '"' + tail
        out.append(line)
    return "".join(out)


def verify_save(save_dir, label, evidence, failures):
    """Save-write-verify cycle for one run. Returns dict of facts or None."""
    save_path = os.path.join(save_dir, "save.vs")
    facts = {"label": label, "save_present": False}
    if not os.path.exists(save_path):
        failures.append(f"SAVE MISSING in {label} run: scr_savegame never wrote save.vs")
        return facts
    facts["save_present"] = True
    ini_text = open(save_path, encoding="utf-8", errors="replace").read()
    sections = parse_ini(save_path)
    facts["path"] = save_path
    facts["bytes"] = os.path.getsize(save_path)

    required_keys = ("room", "theroom", "Player Info", "Equipment", "Rcrds", "Cheats")
    if "Save1" not in sections:
        failures.append(f"save.vs ({label}) has no [Save1] section — structurally invalid INI")
    else:
        missing = [k for k in required_keys if k not in sections["Save1"]]
        if missing:
            failures.append(f"save.vs ({label}) missing keys {missing} — structurally invalid INI")
        else:
            evidence.append(f"{label}: save.vs structurally valid (Save1 section, "
                            f"{len(sections['Save1'])} keys, theroom={sections['Save1']['theroom']})")
            facts["theroom"] = sections["Save1"]["theroom"]
            player_info = sections["Save1"]["Player Info"]
            if len(player_info) < 200 or any(c not in "0123456789ABCDEFabcdef" for c in player_info[:200]):
                failures.append(f"save.vs ({label}) Player Info grid is not valid hex — corrupt ds_grid_write")
            else:
                facts["player_info_len"] = len(player_info)

    for backup in ("save_backup_1.vs", "save_backup_2.vs", "settings.vs"):
        facts[backup] = os.path.exists(os.path.join(save_dir, backup))
    if not facts["save_backup_1.vs"] or not facts["save_backup_2.vs"]:
        failures.append(f"{label}: save backups missing (scr_savebackup rotation broken)")
    else:
        evidence.append(f"{label}: save backup rotation present (save_backup_1/2.vs)")

    facts["masked_text"] = mask_volatile(ini_text)
    return facts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--original", default=base.DONOR_DIR, help="donor original data.win dir")
    ap.add_argument("--rebuilt", required=True, help="rebuilt data.win dir")
    ap.add_argument("--out", required=True, help="output workdir (MUST be absolute)")
    ap.add_argument("--suite", default=DEFAULT_SUITE, help="playback suite json")
    args = ap.parse_args()

    if not os.path.isabs(args.out):
        print("HARNESS ERROR: --out must be absolute (the runner resolves the dump path "
              "against the game dir; a relative --out silently loses the state dumps)",
              file=sys.stderr)
        return 2
    workdir = args.out
    os.makedirs(workdir, exist_ok=True)

    for path, what in [(base.BUTTERSCOTCH, "butterscotch binary"),
                       (args.suite, "playback suite"),
                       (os.path.join(args.original, "data.win"), "original data.win"),
                       (os.path.join(args.rebuilt, "data.win"), "rebuilt data.win")]:
        if not os.path.exists(path):
            print(f"HARNESS ERROR: missing {what}: {path}", file=sys.stderr)
            return 2

    try:
        verified = base.verify_donor_sha256(os.path.abspath(args.original))
        print(f"donor sha256 verified: {', '.join(verified)}")
    except Exception as ex:
        print(f"HARNESS ERROR: donor verification failed: {ex}", file=sys.stderr)
        return 2

    runner_inputs, meta = strip_meta(args.suite, workdir)
    exit_frame = int(meta.get("exit_frame", 5800))
    dump_frame = int(meta.get("dump_frame", exit_frame - 1))
    seed = int(meta.get("seed", 1337))

    print(f"running playbacks in parallel: original + rebuilt (exit frame {exit_frame}, seed {seed}) ...", flush=True)
    t0 = time.time()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_o = pool.submit(run_playback, args.original, "orig", workdir, runner_inputs, exit_frame, dump_frame, seed)
        fut_r = pool.submit(run_playback, args.rebuilt, "rebuilt", workdir, runner_inputs, exit_frame, dump_frame, seed)
        log_orig, dump_orig, save_orig, rc_orig = fut_o.result()
        log_reb, dump_reb, save_reb, rc_reb = fut_r.result()
    print(f"  both done in {time.time() - t0:.1f}s (rc orig={rc_orig}, rebuilt={rc_reb})")

    parsed = {
        "orig": base.parse_log(log_orig),
        "rebuilt": base.parse_log(log_reb),
    }

    failures = []
    evidence = []

    # --- room sequence ---
    seq_o = [(a, b) for _, a, b in parsed["orig"]["transitions"]]
    seq_r = [(a, b) for _, a, b in parsed["rebuilt"]["transitions"]]
    if seq_o != seq_r:
        failures.append(
            f"ROOM SEQUENCE DIVERGENCE: original {len(seq_o)} transitions vs rebuilt {len(seq_r)}\n"
            f"  orig:    {seq_o[:8]}\n  rebuilt: {seq_r[:8]}"
        )
    else:
        evidence.append(f"room sequence identical: {len(seq_o)} transitions")

    # --- runtime errors ---
    if parsed["rebuilt"]["errors"]:
        failures.append(f"RUNTIME ERRORS IN REBUILT: {parsed['rebuilt']['errors'][:5]}")
    if parsed["orig"]["errors"]:
        failures.append(f"RUNTIME ERRORS IN ORIGINAL (baseline broken): {parsed['orig']['errors'][:5]}")
    if not parsed["rebuilt"]["errors"] and not parsed["orig"]["errors"]:
        evidence.append("zero runtime errors in both runs")

    # --- completion ---
    for side in ("orig", "rebuilt"):
        p = parsed[side]
        if not p["completed"]:
            failures.append(f"{side}: did not reach exit frame {exit_frame}")
        if not p["clean_exit"]:
            failures.append(f"{side}: no clean-exit marker (crash or hang)")
    if parsed["orig"]["completed"] and parsed["rebuilt"]["completed"]:
        evidence.append(f"both runs completed full {exit_frame}-frame budget cleanly")

    # --- per-room frame counts ---
    segs_o = parsed["orig"]["segments"]
    segs_r = parsed["rebuilt"]["segments"]
    if len(segs_o) == len(segs_r):
        drifted = [(s["room"], s["frames"], r["frames"])
                   for s, r in zip(segs_o, segs_r) if s["frames"] != r["frames"]]
        hard_drift = [(room, a, b) for room, a, b in drifted if abs(a - b) > 1]
        if hard_drift:
            failures.append(f"PER-ROOM FRAME COUNT DIVERGENCE beyond +-1 jitter: {hard_drift[:8]}")
        elif drifted:
            evidence.append(f"per-room frame counts within +-1 log-jitter tolerance "
                            f"({len(drifted)} segments jittered)")
        else:
            evidence.append(f"per-room frame counts identical across {len(segs_o)} room segments")
    else:
        failures.append(f"room segment count differs: {len(segs_o)} vs {len(segs_r)}")

    # --- end-of-suite frame dump comparison ---
    missing_dumps = [p for p in (dump_orig, dump_reb) if not os.path.exists(p)]
    if missing_dumps:
        failures.append(f"FRAME DUMPS MISSING (state comparison impossible): {missing_dumps}")
    else:
        equal, summary = base.compare_dumps(dump_orig, dump_reb)
        if equal is True:
            evidence.append(f"frame-{dump_frame} full-state dumps identical after method-ref normalization")
        elif equal is False:
            failures.append(f"FRAME DUMP DIVERGENCE at frame {dump_frame}:\n{summary}")
        else:
            failures.append(f"frame dump comparison indeterminate: {summary}")

    # --- save-write-verify cycle ---
    fo = verify_save(save_orig, "orig", evidence, failures)
    fr = verify_save(save_reb, "rebuilt", evidence, failures)
    if fo.get("masked_text") and fr.get("masked_text"):
        if fo["masked_text"] == fr["masked_text"]:
            evidence.append("save.vs identical across original/rebuilt (wall-clock playtime cell masked)")
        else:
            la = fo["masked_text"].splitlines()
            lb = fr["masked_text"].splitlines()
            diffs = []
            for x, y in zip(la, lb):
                if x != y:
                    diffs.append(f"  {x.split('=')[0]}: {x[:60]}... vs {y[:60]}...")
            if len(la) != len(lb):
                diffs.append(f"  line count differs: {len(la)} vs {len(lb)}")
            failures.append("SAVE DIVERGENCE original vs rebuilt (beyond volatile playtime):\n"
                            + "\n".join(diffs[:8]))
        # backups are pure copies of prior save states — byte-exact comparison
        for backup in ("save_backup_1.vs", "save_backup_2.vs"):
            pa = os.path.join(save_orig, backup)
            pb = os.path.join(save_reb, backup)
            if os.path.exists(pa) and os.path.exists(pb):
                ba = mask_volatile(open(pa, encoding="utf-8", errors="replace").read())
                bb = mask_volatile(open(pb, encoding="utf-8", errors="replace").read())
                if ba != bb:
                    failures.append(f"SAVE BACKUP DIVERGENCE: {backup} differs original vs rebuilt")
        sa_path = os.path.join(save_orig, "settings.vs")
        sb_path = os.path.join(save_reb, "settings.vs")
        if os.path.exists(sa_path) and os.path.exists(sb_path):
            if open(sa_path, "rb").read() == open(sb_path, "rb").read():
                evidence.append("settings.vs byte-identical across original/rebuilt")
            else:
                failures.append("SETTINGS DIVERGENCE: settings.vs differs original vs rebuilt")

    verdict = "PASS" if not failures else "FAIL"
    results = {
        "verdict": verdict,
        "exit_frame": exit_frame,
        "seed": seed,
        "suite": os.path.abspath(args.suite),
        "evidence": evidence,
        "failures": failures,
        "orig": {
            "transitions": len(seq_o),
            "segments": parsed["orig"]["segments"],
            "errors": parsed["orig"]["errors"],
            "completed": parsed["orig"]["completed"],
            "save_facts": {k: v for k, v in (fo or {}).items() if k != "masked_text"},
        },
        "rebuilt": {
            "transitions": len(seq_r),
            "segments": parsed["rebuilt"]["segments"],
            "errors": parsed["rebuilt"]["errors"],
            "completed": parsed["rebuilt"]["completed"],
            "save_facts": {k: v for k, v in (fr or {}).items() if k != "masked_text"},
        },
    }
    out_path = os.path.join(workdir, "playback-diff-result.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\n=== PLAYBACK DIFF: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for f_ in failures:
        print(f"  - {f_}")
    print(f"result json: {out_path}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
