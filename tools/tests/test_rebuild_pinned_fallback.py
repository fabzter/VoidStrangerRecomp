#!/usr/bin/env python3
"""Pinned-fallback isolation test for vstool rebuild (per-entry strategy).

Proves the bytecode-pinning fallback path actually works in isolation, using
vstool's --inject-fault-index test hook to force one entry to fail compile:

  1. baseline run (--limit 3): all 3 entries recompile, 0 pinned — the
     environment is not what pins anything.
  2. fault-injected run (--limit 3 --inject-fault-index 1): exactly ONE entry
     lands in pinned (the injected one), and BOTH neighbors still recompile —
     the post-failure neighbor (index 2) being the CompileGroup-contamination
     probe: if a failed compile poisoned the reused CompileGroup, subsequent
     entries would pin too.
  3. donor-verification gates (fail closed): a data.win without SHA256SUMS.txt
     and a data.win with a mismatching sums entry must both refuse to rebuild
     before loading anything.

Exit 0 = all assertions pass, 1 = failure, 2 = harness error (missing inputs).

Usage: python3 tools/tests/test_rebuild_pinned_fallback.py [--keep]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DONOR = os.path.join(REPO, "original", "data.win")
VSTOOL_DIR = os.path.join(REPO, "tools", "vstool")
VSTOOL_BIN = os.path.join(VSTOOL_DIR, "bin", "Debug", "net10.0", "vstool")
VSTOOL_DLL = os.path.join(VSTOOL_DIR, "bin", "Debug", "net10.0", "vstool.dll")

INJECT_INDEX = 1
LIMIT = 3
TIMEOUT_S = 300


def vstool_cmd():
    if os.path.exists(VSTOOL_BIN):
        return [VSTOOL_BIN]
    if os.path.exists(VSTOOL_DLL):
        return ["dotnet", VSTOOL_DLL]
    return None


# Host pathology (documented in the Task-1/Task-2 reports): this machine
# probabilistically SIGKILLs memory-heavy processes (dotnet build, vstool) in
# windows — the kill is external (rc -9), produces zero output, and is NOT a
# verdict signal. Retries are cheap for --limit 3 runs; treat a killed run as
# an environmental retry, never as test evidence. A run that exits nonzero for
# a REAL reason (usage error, verification refusal) is returned immediately.
MAX_RUN_ATTEMPTS = 5


TREE = os.path.join(REPO, "tree")


def run_rebuild(outdir, extra_args, donor=DONOR):
    # rebuild is tree-driven since Task 5 (donor+patch builder): --tree is
    # required, positional donor/outdir retained as the legacy form.
    cmd = vstool_cmd() + ["rebuild", donor, outdir, "--tree", TREE] + extra_args
    last = None
    for attempt in range(1, MAX_RUN_ATTEMPTS + 1):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
        except subprocess.TimeoutExpired:
            print(f"  run attempt {attempt}: timeout after {TIMEOUT_S}s — retrying", flush=True)
            continue
        last = proc
        if proc.returncode == -9 or proc.returncode == -11:
            # SIGKILL/SIGSEGV with no report written: windowed host kill, retry.
            if not os.path.exists(os.path.join(outdir, "rebuild-report.json")):
                print(f"  run attempt {attempt}: killed externally (rc={proc.returncode}) — retrying", flush=True)
                continue
        return proc
    return last


def read_report(outdir):
    path = os.path.join(outdir, "rebuild-report.json")
    if not os.path.exists(path):
        return None
    try:
        return json.load(open(path))
    except json.JSONDecodeError:
        return None  # torn write from a killed run — treat as missing, retry covers it


def read_journal(outdir):
    path = os.path.join(outdir, "rebuild-progress.ndjson")
    entries = []
    if os.path.exists(path):
        for line in open(path):
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    if not os.path.exists(DONOR):
        print(f"HARNESS ERROR: donor missing: {DONOR}", file=sys.stderr)
        return 2
    if vstool_cmd() is None:
        print(f"HARNESS ERROR: vstool not built — expected {VSTOOL_BIN} or {VSTOOL_DLL}. "
              "Run: dotnet build tools/vstool", file=sys.stderr)
        return 2
    if not os.path.isdir(TREE):
        print(f"HARNESS ERROR: tree missing: {TREE} — run python3 tools/treebuilder/build.py", file=sys.stderr)
        return 2

    workdir = tempfile.mkdtemp(prefix="pinned-fallback-")
    print(f"workdir: {workdir}")
    failures = []
    evidence = []

    # ---------- run 1: baseline control ----------
    print(f"run 1/4: baseline rebuild (--limit {LIMIT}) ...", flush=True)
    base_dir = os.path.join(workdir, "baseline")
    proc = run_rebuild(base_dir, ["--limit", str(LIMIT)])
    if proc.returncode != 0:
        failures.append(f"baseline rebuild exited {proc.returncode}: {proc.stderr[-500:]}")
    else:
        rep = read_report(base_dir)
        if rep is None:
            failures.append("baseline: rebuild-report.json missing")
        else:
            if rep["recompiled"] == LIMIT and len(rep["pinned"]) == 0:
                evidence.append(f"baseline control: {rep['recompiled']}/{LIMIT} recompiled, 0 pinned — "
                                "nothing pins without the injected fault")
            else:
                failures.append(f"baseline control dirty: recompiled={rep['recompiled']} "
                                f"pinned={len(rep['pinned'])} (expected {LIMIT}/0) — "
                                "the environment itself pins entries, injection proves nothing")
            if rep.get("donorSha256Verified") is True:
                evidence.append("baseline report: donorSha256Verified=true")
            else:
                failures.append("baseline report: donorSha256Verified is not true — donor gate not enforced")

    # ---------- run 2: fault-injected ----------
    print(f"run 2/4: fault-injected rebuild (--limit {LIMIT} --inject-fault-index {INJECT_INDEX}) ...", flush=True)
    inj_dir = os.path.join(workdir, "injected")
    proc = run_rebuild(inj_dir, ["--limit", str(LIMIT), "--inject-fault-index", str(INJECT_INDEX)])
    if proc.returncode != 0:
        failures.append(f"injected rebuild exited {proc.returncode}: {proc.stderr[-500:]}")
    else:
        rep = read_report(inj_dir)
        journal = read_journal(inj_dir)
        if rep is None:
            failures.append("injected: rebuild-report.json missing")
        else:
            pinned = rep["pinned"]
            recompiled = rep["recompiled"]

            # exactly one pinned entry
            if len(pinned) == 1:
                evidence.append(f"exactly 1 entry pinned: {pinned[0]['entry']}")
            else:
                failures.append(f"expected exactly 1 pinned entry, got {len(pinned)}: "
                                f"{[p['entry'] for p in pinned]}")

            # neighbors still recompile — contamination probe:
            # INJECT_INDEX=1 of LIMIT=3 means index 0 (pre-failure) and index 2
            # (post-failure) must both recompile. Index 2 is the critical one:
            # it compiles in the CompileGroup AFTER the failure; if the failed
            # compile contaminated the group, index 2 would pin or error too.
            if recompiled == LIMIT - 1:
                evidence.append(f"neighbors recompiled: {recompiled}/{LIMIT - 1} — "
                                "post-failure entries unaffected (CompileGroup isolation proven)")
            else:
                failures.append(f"expected {LIMIT - 1} recompiled neighbors, got {recompiled} — "
                                "compile contamination across entries suspected")

            # the pinned entry is exactly the injected one (journal cross-check)
            fault_entries = [j["entry"] for j in journal if j.get("status") == "fault-injected"]
            pinned_entries = [p["entry"] for p in pinned]
            if fault_entries and pinned_entries == fault_entries:
                evidence.append(f"journal cross-check: pinned entry == fault-injected entry ({fault_entries[0]})")
            elif fault_entries:
                failures.append(f"journal mismatch: fault-injected {fault_entries} vs pinned {pinned_entries}")
            else:
                failures.append("no fault-injected journal entry — injection never fired")

            # the pinned entry carried a real compile error message
            if pinned and pinned[0]["error"]:
                evidence.append(f"pinned error recorded: {pinned[0]['error'][:80]}")
            elif pinned:
                failures.append("pinned entry has empty error message")

            # output still written — the rebuild completes despite pinning
            if os.path.exists(os.path.join(inj_dir, "data.win")):
                evidence.append("rebuild completed and wrote data.win despite the pinned entry")
            else:
                failures.append("injected run wrote no data.win — pinning aborted the rebuild")

    # ---------- run 3: donor without SHA256SUMS.txt must refuse ----------
    print("run 3/4: missing-SHA256SUMS refusal ...", flush=True)
    fake_dir = os.path.join(workdir, "fake-donor")
    os.makedirs(fake_dir, exist_ok=True)
    with open(os.path.join(fake_dir, "data.win"), "wb") as f:
        f.write(b"x")  # content irrelevant: verification must fail before loading
    proc = run_rebuild(os.path.join(workdir, "out-nosums"), ["--limit", "1"], donor=os.path.join(fake_dir, "data.win"))
    if proc.returncode == 2 and "SHA256SUMS" in proc.stderr:
        evidence.append("fail-closed proven: donor without SHA256SUMS.txt refused (exit 2, before load)")
    else:
        failures.append(f"donor without SHA256SUMS.txt not refused properly: rc={proc.returncode} "
                        f"stderr={proc.stderr[-300:]}")

    # ---------- run 4: mismatching sha256 must refuse ----------
    print("run 4/4: sha256-mismatch refusal ...", flush=True)
    with open(os.path.join(fake_dir, "SHA256SUMS.txt"), "w") as f:
        f.write("0" * 64 + "  data.win\n")
    proc = run_rebuild(os.path.join(workdir, "out-mismatch"), ["--limit", "1"], donor=os.path.join(fake_dir, "data.win"))
    if proc.returncode == 2 and "sha256 mismatch" in proc.stderr:
        evidence.append("fail-closed proven: sha256-mismatched donor refused (exit 2, before load)")
    else:
        failures.append(f"sha256-mismatched donor not refused properly: rc={proc.returncode} "
                        f"stderr={proc.stderr[-300:]}")

    # ---------- run 5: present-but-unpinned companion must refuse (tri-state fix) ----------
    print("run 5/5: unpinned-companion refusal (tri-state fix) ...", flush=True)
    tri_dir = os.path.join(workdir, "tri-donor")
    os.makedirs(tri_dir, exist_ok=True)
    # real data.win with its real hash pinned; audiogroup1.dat present but NOT pinned
    shutil.copyfile(DONOR, os.path.join(tri_dir, "data.win"))
    shutil.copyfile(os.path.join(os.path.dirname(DONOR), "audiogroup1.dat"),
                    os.path.join(tri_dir, "audiogroup1.dat"))
    import hashlib
    h = hashlib.sha256(open(DONOR, "rb").read()).hexdigest()
    with open(os.path.join(tri_dir, "SHA256SUMS.txt"), "w") as f:
        f.write(h + "  data.win\n")
    proc = run_rebuild(os.path.join(workdir, "out-unpinned"), ["--limit", "1"],
                       donor=os.path.join(tri_dir, "data.win"))
    if proc.returncode == 2 and "no entry in SHA256SUMS" in proc.stderr:
        evidence.append("tri-state fix proven: present-but-unpinned companion refused (exit 2, before load)")
    elif proc.returncode == 0:
        failures.append("present-but-unpinned companion was NOT refused — tri-state bug regressed "
                        "(report would claim donorSha256Verified=true over an unverified input)")
    else:
        failures.append(f"unpinned-companion refusal malformed: rc={proc.returncode} stderr={proc.stderr[-300:]}")

    verdict = "PASS" if not failures else "FAIL"
    result = {"verdict": verdict, "evidence": evidence, "failures": failures}
    with open(os.path.join(workdir, "pinned-fallback-result.json"), "w") as f:
        json.dump(result, f, indent=2)

    print(f"\n=== VERDICT: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for f_ in failures:
        print(f"  - {f_}")
    if not args.keep and verdict == "PASS":
        shutil.rmtree(workdir, ignore_errors=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
