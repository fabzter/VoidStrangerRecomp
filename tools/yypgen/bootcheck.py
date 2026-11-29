#!/usr/bin/env python3
"""bootcheck — the boot verification loop: launch the signed .app, capture
the runner debug log, parse it, classify failures.

Consumes:
  signed <DisplayName>.app from the Task 4 pipeline (build_app.run_pipeline)

Produces:
  verify(app_path, timeout=30) -> BootReport
  parse_log(path) -> dict of boot signals
  classify(parsed) -> None | csv-missing | crash-before-start | runtime-GML-error
  passes(parsed)  -> bool

Facts encoded here (controller-verified 2026-11-28, boot probes):

1. Boot invocation (verbatim): the bundle is ad-hoc re-signed first when the
   strict deep verify fails (NSCocoaErrorDomain 256 otherwise), then launched
       open -n <app> --args -debugoutput <log> -output <log>
   The runner process is `Mac_Runner` (exact comm name). Both flags point at
   the SAME file — probe-verified correct.
2. Healthy boot signature (dr2test-2023run.log + T3 boot probe): "Run_Start"
   then "About to startroom", "Total memory used", "**Entering main loop**".
   The first room runs inside the main loop — obj_begin's Game Start /
   obj_game's Create execute there — so Entering-main-loop IS the
   room-entry signal the runner emits; there is no per-room log line.
3. PASS criteria (brief): log shows Run_Start, reaches Entering main loop
   (first-room entry), ZERO all-caps ERROR lines at/after Run_Start INSIDE THE
   OBSERVATION WINDOW. final-fixwave M2 correction: the original wording
   overstated the claim — the poll loop exits the moment Entering-main-loop
   appears and the log is parsed after settle (~1.5s default) + teardown, so
   the window is measured (detection -> final parse), reported as
   observation_s in BootReport/boot-report.json and disclosed in summary().
   A runtime error first surfacing AFTER the window escapes the boot gate by
   design; both real regressions caught on this branch fire in the first
   frames, well inside it.
4. Failure classes (brief): csv-missing / crash-before-start /
   runtime-GML-error. Signatures:
     csv-missing:        "ERROR!!! :: Failed to open file: voidstranger_data.csv"
     crash-before-start: log never reaches Run_Start (process died in load)
     runtime-GML-error:  all-caps ERROR line(s) at/after Run_Start, non-csv
   Precedence: csv-missing is the root cause and wins over the trailing
   buffer_get_size GML error its cascade produces.
5. The CAUTION csv_to_grid UTF-8-BOM line is benign — the XOR-obfuscated
   csv loads fine with it (spike 2 evidence); it is NOT csv-missing and NOT
   an ERROR line (titlecase/capitalized only).
6. ERROR block capture: a block starts at a line containing all-caps
   'ERROR' and runs to the end of the contiguous non-blank traceback
   (banner lines, gml_Script_/gml_Object_ frames, detail lines). 'Create
   Error Form' is a benign titlecase phase line, never an ERROR line.
7. Process handling: `open -n` returns immediately; pgrep -x Mac_Runner is
   scanned BEFORE launch and the kill targets exactly the pid-set DIFFERENCE
   — never pre-existing Mac_Runner processes (the user may have one running).
8. Boot takes ~5-15s (game.ios load + audio groups + room entry). The loop
   polls the log for Entering main loop / an ERROR!!! line; on detection it
   settles, screenshots, SIGKILLs the boot pids, and parses the final log.
9. ENVIRONMENT POISON — crash-history persistent-state prompt. Once ANY boot
   has crashed (SIGSEGV mid-load), macOS NSPersistentUIRestorer blocks every
   subsequent launch in `promptToIgnorePersistentStateWithCrashHistory:`
   BEFORE the runner initializes — the process stays alive forever, zero log
   lines, looks exactly like a crash-before-start hang (sample-verified
   2026-11-28). The neutralization (documented OrbStack/Brave workaround,
   idempotent per-app preference write):
       defaults write <bundle-id> ApplePersistenceIgnoreState -bool YES
       defaults write <bundle-id> NSQuitAlwaysKeepsWindows -bool false
   bootcheck writes both before every launch (prep_env) — it is a harness
   concern, never game content. The hang it fixes MUST NOT be misread as an
   asset/content error.
10. LIVENESS GATE (review I1, 2026-11-28): the log-only PASS gate is blind to
   a silent post-main-loop death — a native crash or early exit writes no
   ERROR lines, so a dead game could otherwise read PASS. boot_pids are
   tracked from first appearance through every poll iteration (never just at
   teardown); once any boot pid has been seen, ALL of them vanishing before
   the teardown scan means the runner died inside the observation window.
   Verdict: dead-runner => FAIL regardless of log shape; classification
   csv-missing > runtime-GML-error > crash-before-start, so the silent-death
   case lands in crash-before-start only when no error signature explains
   the death. Caveat documented: a process exiting cleanly inside the window
   (Void Stranger never does — it runs until killed) is indistinguishable
   from a crash at pgrep granularity; the classification errs toward FAIL,
   never toward a false PASS.
"""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

RUNNER_COMM = "Mac_Runner"
CSV_MISSING_RE = re.compile(r"ERROR!!! :: Failed to open file: (\S+)")
ERROR_TOKEN = "ERROR"
MARKER_RUN_START = "Run_Start"
MARKER_ENTERING = "Entering main loop"
MARKER_ERROR_FAST = "ERROR!!!"

CLASS_CSV_MISSING = "csv-missing"
CLASS_CRASH = "crash-before-start"
CLASS_RUNTIME = "runtime-GML-error"


class BootcheckError(Exception):
    """Harness-level failure — open/launch/screencapture broken. Distinct
    from a game-boot verdict: raising means the verification itself did not
    run, never that the game failed."""


# ----------------------------------------------------------------------
# log parser
# ----------------------------------------------------------------------

def _error_blocks(lines, start_index):
    """Capture ERROR blocks in lines[start_index:]. A block starts at a line
    containing the all-caps token ERROR and continues through the contiguous
    non-blank traceback — banner/underscore lines and gml frame lines. Lines
    separated by blanks start new blocks. Returns (blocks, error_lines_flat).
    """
    blocks = []
    current = []
    for line in lines[start_index:]:
        stripped = line.strip()
        if ERROR_TOKEN in line:
            if current:
                blocks.append("\n".join(current))
            current = [stripped]
            continue
        if current:
            if stripped:
                current.append(stripped)
            else:
                blocks.append("\n".join(current))
                current = []
    if current:
        blocks.append("\n".join(current))
    flat = []
    for b in blocks:
        flat.extend(b.splitlines())
    return blocks, flat


def parse_log(path_or_text):
    """Parse a runner debug log (path or raw text) into boot signals:

      run_start / entering_main_loop / about_to_startroom: bools
      csv_missing:            bool — the voidstranger_data.csv open failure
      errors_after_run_start: list of ERROR blocks (multi-line strings)
      errors_before_run_start: same, before Run_Start
      error_lines:            flat lines of all error blocks
      first_room_evidence:    entering_main_loop — the room-entry signal
                              the macOS runner emits (fact #2)
    """
    if os.path.exists(str(path_or_text)) and "\n" not in str(path_or_text) \
            and len(str(path_or_text)) < 4096:
        with open(path_or_text, encoding="utf-8", errors="replace") as f:
            text = f.read()
    else:
        text = str(path_or_text)
    lines = text.splitlines()

    idx_run_start = None
    idx_entering = None
    idx_startroom = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if idx_run_start is None and stripped == MARKER_RUN_START:
            idx_run_start = i
        if idx_entering is None and stripped.startswith(MARKER_ENTERING):
            idx_entering = i
        if idx_startroom is None and stripped.startswith("About to startroom"):
            idx_startroom = i

    csv_missing = bool(CSV_MISSING_RE.search(text))
    # csv-missing signature files: which file failed (evidence detail)
    csv_file = None
    m = CSV_MISSING_RE.search(text)
    if m:
        csv_file = m.group(1)

    blocks_after = []
    blocks_before = []
    if idx_run_start is not None:
        blocks_after, _flat_after = _error_blocks(lines, idx_run_start)
        blocks_before, _flat_before = _error_blocks(lines, 0) \
            if idx_run_start > 0 else ([], [])
        # keep before-blocks strictly before Run_Start
        blocks_before = []
        current = []
        for line in lines[:idx_run_start]:
            stripped = line.strip()
            if ERROR_TOKEN in line:
                if current:
                    blocks_before.append("\n".join(current))
                current = [stripped]
            elif current and stripped:
                current.append(stripped)
            elif current:
                blocks_before.append("\n".join(current))
                current = []
        if current:
            blocks_before.append("\n".join(current))
    else:
        blocks_before, _flat_before = _error_blocks(lines, 0)

    error_lines = []
    for b in blocks_after + blocks_before:
        error_lines.extend(b.splitlines())

    return {
        "run_start": idx_run_start is not None,
        "entering_main_loop": idx_entering is not None,
        "about_to_startroom": idx_startroom is not None,
        "csv_missing": csv_missing,
        "csv_missing_file": csv_file,
        "errors_after_run_start": blocks_after,
        "errors_before_run_start": blocks_before,
        "error_lines": error_lines,
        "first_room_evidence": idx_entering is not None,
        "line_count": len(lines),
    }


def classify(parsed):
    """None (healthy) or exactly one of csv-missing / crash-before-start /
    runtime-GML-error. csv-missing wins over its cascade GML errors."""
    if parsed["csv_missing"]:
        return CLASS_CSV_MISSING
    if not parsed["run_start"]:
        return CLASS_CRASH
    if parsed["errors_after_run_start"]:
        return CLASS_RUNTIME
    if not parsed["entering_main_loop"]:
        # reached Run_Start but never the main loop and no error signature —
        # the runner died or hung in first-room setup: crash class, the
        # evidence is the truncated boot
        return CLASS_CRASH
    return None


def passes(parsed):
    """The brief verdict gate: Run_Start AND first-room entry (Entering
    main loop) AND zero ERROR lines at/after Run_Start."""
    return bool(
        parsed["run_start"]
        and parsed["entering_main_loop"]
        and not parsed["errors_after_run_start"]
    )


# ----------------------------------------------------------------------
# live process plumbing (injectable for tests)
# ----------------------------------------------------------------------

def default_pids_fn():
    """pgrep -x Mac_Runner — exact comm match. Empty list when none."""
    proc = subprocess.run(["pgrep", "-x", RUNNER_COMM],
                          capture_output=True, text=True)
    pids = []
    for tok in proc.stdout.split():
        try:
            pids.append(int(tok))
        except ValueError:
            pass
    return pids


def default_kill_fn(pid):
    try:
        os.kill(pid, signal.SIGKILL)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def default_launch_fn(app_path, log_path):
    """open -n <app> --args -debugoutput <log> -output <log> — verbatim fact
    #1. Raises BootcheckError when launch itself fails (harness defect)."""
    proc = subprocess.run(
        ["open", "-n", app_path, "--args",
         "-debugoutput", log_path, "-output", log_path],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise BootcheckError(
            "`open -n` failed rc=%d on %s — harness defect, not a boot "
            "verdict:\n%s%s" % (proc.returncode, app_path,
                                proc.stdout, proc.stderr))
    return proc


def default_screencapture_fn(out_path):
    proc = subprocess.run(["screencapture", "-x", out_path],
                          capture_output=True, text=True)
    if proc.returncode != 0 or not os.path.isfile(out_path):
        raise BootcheckError(
            "screencapture failed rc=%d on %s\n%s%s"
            % (proc.returncode, out_path, proc.stdout, proc.stderr))
    return out_path


def default_sign_check_fn(app_path):
    proc = subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", str(app_path)],
        capture_output=True, text=True)
    return proc.returncode == 0


def read_bundle_id(app_path):
    """CFBundleIdentifier from the app's Info.plist. None when unreadable."""
    plist = os.path.join(app_path, "Contents", "Info.plist")
    if not os.path.isfile(plist):
        return None
    try:
        import plistlib
        with open(plist, "rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier")
    except Exception:
        return None


def prep_env(app_path):
    """Neutralize the crash-history persistent-state prompt for this app's
    bundle id (fact #9). Idempotent per-app preference writes; failures are
    tolerated (a missing defaults write degrades to the pre-fix behavior,
    never breaks the launch). Returns the bundle id written, or None."""
    bid = read_bundle_id(app_path)
    if not bid:
        return None
    for key, val in (("ApplePersistenceIgnoreState", "YES"),
                     ("NSQuitAlwaysKeepsWindows", "false")):
        try:
            subprocess.run(["defaults", "write", bid, key, "-bool", val],
                           capture_output=True, timeout=10)
        except Exception:
            pass
    return bid


# ----------------------------------------------------------------------
# BootReport
# ----------------------------------------------------------------------

class BootReport:
    def __init__(self, **kw):
        self.verdict = kw.get("verdict")          # PASS | FAIL
        self.failure_class = kw.get("failure_class")
        self.error_lines = kw.get("error_lines", [])
        self.errors = kw.get("errors", [])        # error BLOCKS after Run_Start
        self.run_start = kw.get("run_start", False)
        self.entering_main_loop = kw.get("entering_main_loop", False)
        self.csv_missing = kw.get("csv_missing", False)
        self.csv_missing_file = kw.get("csv_missing_file")
        self.log_path = kw.get("log_path")
        self.screenshot_path = kw.get("screenshot_path")
        self.app_path = kw.get("app_path")
        self.duration_s = kw.get("duration_s")
        self.timed_out = kw.get("timed_out", False)
        self.boot_pids = kw.get("boot_pids", [])
        self.runner_died = kw.get("runner_died", False)
        self.error = kw.get("error")              # harness-level note, if any
        self.observation_s = kw.get("observation_s")  # measured post-detection window (M2)

    def summary(self):
        obs = ("observation_window=%.1fs" % self.observation_s) if self.observation_s is not None \
            else "observation_window=none(no detection)"
        return ("verdict=%s class=%s run_start=%s main_loop=%s errors=%d "
                "timed_out=%s runner_died=%s duration=%.1fs %s"
                % (self.verdict, self.failure_class, self.run_start,
                   self.entering_main_loop, len(self.errors),
                   self.timed_out, self.runner_died, self.duration_s or -1, obs))

    def to_dict(self):
        return {
            "verdict": self.verdict,
            "failure_class": self.failure_class,
            "error_lines": self.error_lines,
            "errors": self.errors,
            "run_start": self.run_start,
            "entering_main_loop": self.entering_main_loop,
            "csv_missing": self.csv_missing,
            "csv_missing_file": self.csv_missing_file,
            "log_path": self.log_path,
            "screenshot_path": self.screenshot_path,
            "app_path": self.app_path,
            "duration_s": self.duration_s,
            "timed_out": self.timed_out,
            "boot_pids": self.boot_pids,
            "runner_died": self.runner_died,
            "observation_s": self.observation_s,
            "error": self.error,
        }


# ----------------------------------------------------------------------
# the verification loop
# ----------------------------------------------------------------------

def verify(app_path, timeout=30, out_dir=None, screenshot=True, settle=1.5,
           poll_interval=0.25, launch_fn=None, pids_fn=None, kill_fn=None,
           screencapture_fn=None, sign_check_fn=None, sign_fn=None,
           prep_fn=None):
    """Boot-verify the signed .app. Full loop:

      1. verify the deep-strict signature; ad-hoc re-sign when it fails
      2. snapshot pre-existing Mac_Runner pids
      3. open -n <app> --args -debugoutput <log> -output <log>
      4. poll the log for Entering-main-loop / ERROR!!! up to timeout,
         tracking boot pids from first appearance through every iteration
      5. settle, screencapture evidence into out_dir
      6. liveness gate: once any boot pid was seen, all of them gone means
         a silent in-window death — FAIL even when the log looks clean
      7. SIGKILL exactly the surviving boot-pid difference
      8. parse the final log, verdict, classify

    Every process/screenshot seam is injectable for tests.
    """
    started = time.time()
    app_path = str(app_path)
    if not os.path.isdir(app_path):
        raise BootcheckError("app bundle missing: %s" % app_path)
    out_dir = out_dir or os.path.join(REPO, "out", "yyp-boot")
    os.makedirs(out_dir, exist_ok=True)
    log_path = os.path.join(out_dir, "boot-debug.log")
    shot_path = os.path.join(out_dir, "boot-screen.png")

    launch_fn = launch_fn or default_launch_fn
    pids_fn = pids_fn or default_pids_fn
    kill_fn = kill_fn or default_kill_fn
    screencapture_fn = screencapture_fn or default_screencapture_fn
    sign_check_fn = sign_check_fn or default_sign_check_fn
    prep_fn = prep_fn if prep_fn is not None else prep_env
    if sign_fn is None:
        import package as package_mod
        sign_fn = package_mod.sign_app

    # fresh log every run — a stale PASS log must never shadow a dead boot
    try:
        os.remove(log_path)
    except FileNotFoundError:
        pass

    # 1. signature
    if not sign_check_fn(app_path):
        sign_fn(app_path)

    # 2/3. environment neutralization + pre-scan + launch
    if prep_fn:
        prep_fn(app_path)
    pre_pids = set(pids_fn())
    launch_fn(app_path, log_path)

    # 4. poll — completion is Entering-main-loop or a fast-fail ERROR!!!.
    #    Boot pids are tracked from first appearance through EVERY iteration:
    #    a pid-set scan only at teardown would miss a crash-and-respawn race
    #    and gives no liveness evidence at all.
    detected = None
    detected_at = None
    timed_out = True
    tracked = set()
    deadline = started + timeout
    while time.time() < deadline:
        tracked |= (set(pids_fn()) - pre_pids)
        if os.path.isfile(log_path):
            try:
                with open(log_path, encoding="utf-8", errors="replace") as f:
                    content = f.read()
            except OSError:
                content = ""
            if MARKER_ENTERING in content:
                detected = "main-loop"
                detected_at = time.time()
                timed_out = False
                break
            if MARKER_ERROR_FAST in content:
                detected = "error"
                detected_at = time.time()
                timed_out = False
                break
        time.sleep(poll_interval)

    # 5. settle + screenshot evidence — on detection AND on timeout. The
    #    hung/erroring window (or its conspicuous absence) IS the evidence
    #    on failure; the runner being alive without ever logging is exactly
    #    the state a screenshot disambiguates.
    if detected and settle:
        time.sleep(settle)
    shot = None
    if screenshot:
        try:
            screencapture_fn(shot_path)
            shot = shot_path
        except BootcheckError:
            shot = None

    # 6/7. liveness gate, then kill exactly the surviving boot difference.
    #    runner_died requires a positive sighting first (tracked nonempty):
    #    a runner that never even appears is already crash-before-start by
    #    the log shape, and pid evidence is inconclusive for it.
    post_pids = set(pids_fn())
    boot_pids = sorted(post_pids - pre_pids)
    tracked |= set(boot_pids)
    alive_tracked = [pid for pid in tracked if pid in post_pids]
    runner_died = bool(tracked) and not alive_tracked
    for pid in boot_pids:
        kill_fn(pid)
    time.sleep(0.3)

    # 8. final parse + verdict. Classification precedence csv > runtime >
    # crash: error signatures explain a death when both are present; only a
    # death with NO error signature lands in crash-before-start.
    # final-fixwave M2: the PASS claim is window-relative. The observation
    # window is measured — detection timestamp to final log parse — and
    # reported, never implied absolute: a runtime error first surfacing after
    # this window escapes the boot gate BY DESIGN (both real regressions on
    # this branch fired in the first frames; probe evidence puts errors ~10
    # lines after Entering-main-loop). The window must be visible in every
    # PASS the gate prints.
    observation_end = time.time()
    observation_s = ((observation_end - detected_at) if detected_at is not None else None)
    if os.path.isfile(log_path):
        parsed = parse_log(log_path)
    else:
        parsed = parse_log("")
    cls = classify(parsed)
    if runner_died and cls is None:
        cls = CLASS_CRASH
    verdict = "PASS" if (passes(parsed) and not timed_out
                         and not runner_died) else "FAIL"

    return BootReport(
        verdict=verdict,
        failure_class=cls if verdict == "FAIL" else None,
        error_lines=parsed["error_lines"] if verdict == "FAIL" else [],
        errors=parsed["errors_after_run_start"],
        run_start=parsed["run_start"],
        entering_main_loop=parsed["entering_main_loop"],
        csv_missing=parsed["csv_missing"],
        csv_missing_file=parsed["csv_missing_file"],
        log_path=log_path if os.path.isfile(log_path) else None,
        screenshot_path=shot,
        app_path=app_path,
        duration_s=time.time() - started,
        timed_out=timed_out,
        boot_pids=boot_pids,
        runner_died=runner_died,
        observation_s=observation_s,
    )


def main(argv):
    """CLI: python3 bootcheck.py <app_path> [--timeout N] [--out DIR]
    [--no-screenshot] — writes boot-report.json into out_dir."""
    import argparse
    parser = argparse.ArgumentParser(description="boot verification loop")
    parser.add_argument("app", help="path to the signed .app")
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--out", default=None)
    parser.add_argument("--settle", type=float, default=1.5)
    parser.add_argument("--no-screenshot", action="store_true")
    args = parser.parse_args(argv[1:])

    rep = verify(args.app, timeout=args.timeout, out_dir=args.out,
                 screenshot=not args.no_screenshot, settle=args.settle)
    print(rep.summary())
    if rep.error_lines:
        print("error lines:")
        for line in rep.error_lines[:12]:
            print("  " + line)
    out_dir = args.out or os.path.join(REPO, "out", "yyp-boot")
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "boot-report.json"), "w",
              encoding="utf-8") as f:
        json.dump(rep.to_dict(), f, indent=2)
        f.write("\n")
    return 0 if rep.verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
