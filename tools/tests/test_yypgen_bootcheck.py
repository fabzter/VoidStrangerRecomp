#!/usr/bin/env python3
"""Task 7 yypgen bootcheck test — debug-log parser, failure classification,
boot orchestration harness.

Verifies tools/yypgen/bootcheck.py:
  (P) parse_log against real captured fixtures:
      - boot-pass.log          healthy T3-era boot shape, steam error block
                               removed (Run_Start -> Entering main loop,
                               zero ERROR lines) => PASS signals all present
      - boot-fail-csv.log      the reference spike log: Run_Start reached,
                               csv buffer_load failure, GML error banner,
                               never enters main loop
      - boot-error-runtime.log real T3 boot: enters main loop, then the
                               steam-symbol GML error fires inside it
      - boot-crash.log         synthetic truncation: runner dies mid
                               chunk-load, never reaches Run_Start
  (C) classify() maps parses to exactly csv-missing / crash-before-start /
      runtime-GML-error / None, precedence correct;
  (V) PASS verdict logic: Run_Start AND Entering-main-loop AND zero ERROR
      lines at/after Run_Start — each failing shape rejects;
  (H) orchestration harness with injected launch/pid/screenshot fakes:
      verify() drives the full launch->poll->kill->parse sequence against a
      fake boot, produces the BootReport fields, writes debug log +
      screenshot evidence into out_dir, kills exactly the NEW Mac_Runner
      pids (never pre-existing ones), honours timeout.

Plain-python asserts run as a script (test_enrichment.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_bootcheck.py
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

FIXTURES = os.path.join(REPO, "tools", "tests", "fixtures")
FX_PASS = os.path.join(FIXTURES, "boot-pass.log")
FX_CSV = os.path.join(FIXTURES, "boot-fail-csv.log")
FX_RUNTIME = os.path.join(FIXTURES, "boot-error-runtime.log")
FX_CRASH = os.path.join(FIXTURES, "boot-crash.log")


def main():
    failures = []
    evidence = []

    def ok(msg):
        evidence.append("ok   - " + msg)

    def bad(msg):
        failures.append(msg)
        evidence.append("FAIL - " + msg)

    def check(cond, msg):
        if cond:
            ok(msg)
        else:
            bad(msg)

    try:
        import bootcheck
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/bootcheck.py: %s" % exc)
        return 1

    # ==================================================================
    # P. parse_log against fixtures
    # ==================================================================
    p_pass = bootcheck.parse_log(FX_PASS)
    check(p_pass["run_start"] is True,
          "P1a pass fixture: Run_Start detected")
    check(p_pass["entering_main_loop"] is True,
          "P1b pass fixture: Entering main loop detected")
    check(p_pass["errors_after_run_start"] == [],
          "P1c pass fixture: zero error lines after Run_Start (got %d)"
          % len(p_pass["errors_after_run_start"]))
    check(p_pass["csv_missing"] is False,
          "P1d pass fixture: csv-missing signature absent (the CAUTION BOM "
          "line must NOT count as csv-missing)")

    p_csv = bootcheck.parse_log(FX_CSV)
    check(p_csv["run_start"] is True,
          "P2a csv fixture: Run_Start detected")
    check(p_csv["csv_missing"] is True,
          "P2b csv fixture: csv-missing signature detected "
          "(ERROR!!! :: Failed to open file: voidstranger_data.csv)")
    check(p_csv["entering_main_loop"] is False,
          "P2c csv fixture: never reaches Entering main loop")
    check(len(p_csv["errors_after_run_start"]) >= 2,
          "P2d csv fixture: error lines captured after Run_Start "
          "(ERROR!!! line + banner ERROR line, got %d)"
          % len(p_csv["errors_after_run_start"]))
    joined = "\n".join(p_csv["errors_after_run_start"])
    check("buffer_get_size" in joined,
          "P2e csv fixture: GML error detail captured (buffer_get_size ...)")
    check("gml_Script_csv_to_grid" in joined,
          "P2f csv fixture: faulting script captured (csv_to_grid)")
    check("obj_begin" in joined,
          "P2g csv fixture: faulting object captured (obj_begin)")

    p_rt = bootcheck.parse_log(FX_RUNTIME)
    check(p_rt["run_start"] is True and p_rt["entering_main_loop"] is True,
          "P3a runtime fixture: Run_Start AND Entering main loop both present")
    check(p_rt["csv_missing"] is False,
          "P3b runtime fixture: csv loaded fine (CAUTION only) — no csv-missing")
    errs = p_rt["errors_after_run_start"]
    check(len(errs) >= 1,
          "P3c runtime fixture: steam GML error lines captured after Run_Start")
    joined_rt = "\n".join(errs)
    check("steam_utils_is_steam_running_on_steam_deck" in joined_rt,
          "P3d runtime fixture: steam symbol named in error detail")
    check("obj_game" in joined_rt,
          "P3e runtime fixture: faulting object obj_game captured")

    p_crash = bootcheck.parse_log(FX_CRASH)
    check(p_crash["run_start"] is False,
          "P4a crash fixture: Run_Start never reached")
    check(p_crash["entering_main_loop"] is False,
          "P4b crash fixture: main loop never reached")

    # P5: banner-line ERROR detection must not false-positive on benign lines
    check("Create Error Form" not in "\n".join(p_pass["errors_after_run_start"]),
          "P5a 'Create Error Form' (titlecase) is NOT an ERROR line")
    check(p_pass["errors_after_run_start"] == [],
          "P5b pass fixture error list exactly empty")

    # ==================================================================
    # C. classification
    # ==================================================================
    check(bootcheck.classify(p_pass) is None,
          "C1 healthy parse classifies as None (no failure class)")
    check(bootcheck.classify(p_csv) == "csv-missing",
          "C2 csv fixture classifies csv-missing")
    check(bootcheck.classify(p_rt) == "runtime-GML-error",
          "C3 runtime fixture classifies runtime-GML-error")
    check(bootcheck.classify(p_crash) == "crash-before-start",
          "C4 crash fixture classifies crash-before-start")
    # precedence: csv signature fires after Run_Start even when other GML
    # errors follow — csv-missing stays the root cause
    check(bootcheck.classify(p_csv) == "csv-missing",
          "C5 csv precedence over the trailing buffer GML error")

    # ==================================================================
    # V. verdict gate
    # ==================================================================
    check(bootcheck.passes(p_pass) is True,
          "V1 pass fixture passes the verdict gate")
    check(bootcheck.passes(p_csv) is False,
          "V2 csv fixture fails the verdict gate")
    check(bootcheck.passes(p_rt) is False,
          "V3 steam-error fixture fails the verdict gate (ERROR after "
          "Run_Start even though main loop entered)")
    check(bootcheck.passes(p_crash) is False,
          "V4 crash fixture fails the verdict gate")

    # ==================================================================
    # H. orchestration harness — verify() with injected fakes
    # ==================================================================
    scratch = tempfile.mkdtemp(prefix="bootcheck-test-")
    fake_app = os.path.join(scratch, "Void Stranger.app")
    os.makedirs(os.path.join(fake_app, "Contents", "MacOS"))
    os.makedirs(os.path.join(fake_app, "Contents", "Resources"))

    def make_fake_launch(fixture, world, delay=0.0):
        """A launch_fn simulating the runner: copies the fixture into the
        debug log path and makes the world's boot pids visible — exactly the
        moment a real boot's Mac_Runner would appear in pgrep."""
        def launch(app_path, log_path):
            def pump():
                if delay:
                    with open(fixture, encoding="utf-8") as f:
                        lines = f.readlines()
                    with open(log_path, "w", encoding="utf-8") as out:
                        for ln in lines:
                            out.write(ln)
                            out.flush()
                            time.sleep(delay / max(len(lines), 1))
                else:
                    shutil.copyfile(fixture, log_path)
            for pid in world.boot:
                if pid not in world.alive:
                    world.alive.append(pid)
            t = threading.Thread(target=pump, daemon=True)
            t.start()
            return t
        return launch

    class FakeWorld:
        """Injectable process/screenshot world. Boot pids become visible only
        when the fake launch runs (via make_fake_launch)."""

        def __init__(self, pre_pids=(), boot_pids=(40001,)):
            self.pre = list(pre_pids)
            self.boot = list(boot_pids)
            self.alive = list(self.pre)
            self.killed = []
            self.screenshots = []

        def pids(self):
            return list(self.alive)

        def kill(self, pid):
            self.killed.append(pid)
            if pid in self.alive:
                self.alive.remove(pid)
            return True

        def screencapture(self, out_path):
            with open(out_path, "wb") as f:
                f.write(b"\x89PNG fake")
            self.screenshots.append(out_path)
            return out_path

    # H1: healthy boot end-to-end through verify()
    world = FakeWorld(pre_pids=(39000,), boot_pids=(40001,))
    launch = make_fake_launch(FX_PASS, world)
    rep = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h1"),
        screenshot=True, settle=0.0, poll_interval=0.02,
        launch_fn=launch, pids_fn=world.pids, kill_fn=world.kill,
        screencapture_fn=world.screencapture, sign_check_fn=lambda app: True)
    check(rep.verdict == "PASS",
          "H1a verify() on healthy fake boot -> PASS (got %s, class %s)"
          % (rep.verdict, rep.failure_class))
    check(rep.failure_class is None,
          "H1b no failure class on PASS")
    check(rep.run_start is True and rep.entering_main_loop is True,
          "H1c BootReport carries run_start/entering_main_loop")
    check(rep.error_lines == [],
          "H1d BootReport error_lines empty")
    check(os.path.isfile(rep.log_path) and os.path.getsize(rep.log_path) > 1000,
          "H1e debug log evidence written into out_dir")
    check(rep.screenshot_path and os.path.isfile(rep.screenshot_path),
          "H1f screenshot evidence written")
    check(40001 in world.killed and 39000 not in world.killed,
          "H1g kill targeted the NEW boot pid only, never the pre-existing "
          "Mac_Runner (killed=%s)" % (world.killed,))
    check(rep.to_dict()["verdict"] == "PASS" and isinstance(rep.summary(), str),
          "H1h BootReport serializes (to_dict) and summarizes")

    # H1-M2 (final-fixwave): the PASS evidence must be window-relative, never
    # an absolute "zero errors after Run_Start" claim — runtime errors first
    # surfacing after the observation window escape the gate by design, and
    # the report must carry the window that was actually observed.
    check(hasattr(rep, "observation_s") and rep.observation_s is not None and rep.observation_s >= 0,
          "H1i BootReport carries observation_s — the measured post-detection "
          "observation window (got %r)" % getattr(rep, "observation_s", "<absent>"))
    check("observation_s" in rep.to_dict(),
          "H1j observation_s serialized in to_dict")
    summ = rep.summary()
    check("window" in summ or "observation" in summ,
          "H1k summary() discloses the observation window — the PASS is "
          "window-relative, never an absolute claim (got %r)" % summ)

    # H1-M2b: with a nonzero settle, the measured observation is at least the
    # settle time — evidence the window is real, not decorative.
    world1b = FakeWorld(pre_pids=(39000,), boot_pids=(40002,))
    launch1b = make_fake_launch(FX_PASS, world1b)
    rep1b = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h1b"),
        screenshot=False, settle=0.5, poll_interval=0.02,
        launch_fn=launch1b, pids_fn=world1b.pids, kill_fn=world1b.kill,
        sign_check_fn=lambda app: True)
    check(rep1b.verdict == "PASS" and rep1b.observation_s is not None and rep1b.observation_s >= 0.45,
          "H1l settle=0.5 yields observation_s >= ~settle (measured, got %r)"
          % getattr(rep1b, "observation_s", "<absent>"))

    # H2: csv-failure boot -> FAIL csv-missing
    world2 = FakeWorld()
    launch2 = make_fake_launch(FX_CSV, world2)
    rep2 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h2"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch2, pids_fn=world2.pids, kill_fn=world2.kill,
        sign_check_fn=lambda app: True)
    check(rep2.verdict == "FAIL" and rep2.failure_class == "csv-missing",
          "H2a csv fixture boot -> FAIL csv-missing (got %s/%s)"
          % (rep2.verdict, rep2.failure_class))
    check(rep2.screenshot_path is None,
          "H2b screenshot=False produces no screenshot")

    # H3: runtime-error boot -> FAIL runtime-GML-error with detail
    world3 = FakeWorld()
    launch3 = make_fake_launch(FX_RUNTIME, world3)
    rep3 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h3"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch3, pids_fn=world3.pids, kill_fn=world3.kill,
        sign_check_fn=lambda app: True)
    check(rep3.verdict == "FAIL" and rep3.failure_class == "runtime-GML-error",
          "H3a steam-error boot -> FAIL runtime-GML-error (got %s/%s)"
          % (rep3.verdict, rep3.failure_class))
    check(any("steam_utils" in e for e in rep3.error_lines),
          "H3b error detail names the steam symbol")

    # H4: crash boot -> FAIL crash-before-start
    world4 = FakeWorld()
    launch4 = make_fake_launch(FX_CRASH, world4)
    rep4 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h4"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch4, pids_fn=world4.pids, kill_fn=world4.kill,
        sign_check_fn=lambda app: True)
    check(rep4.verdict == "FAIL" and rep4.failure_class == "crash-before-start",
          "H4 crash boot -> FAIL crash-before-start (got %s/%s)"
          % (rep4.verdict, rep4.failure_class))

    # H5: timeout — log never appears / never grows to completion
    def null_launch(app_path, log_path):
        return None  # nothing ever written

    world5 = FakeWorld()
    rep5 = bootcheck.verify(
        fake_app, timeout=1.0, out_dir=os.path.join(scratch, "h5"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=null_launch, pids_fn=world5.pids, kill_fn=world5.kill,
        sign_check_fn=lambda app: True)
    check(rep5.verdict == "FAIL" and rep5.failure_class == "crash-before-start",
          "H5a no-log timeout -> FAIL crash-before-start (got %s/%s)"
          % (rep5.verdict, rep5.failure_class))
    check(rep5.timed_out is True,
          "H5b BootReport flags timed_out")

    # H7: screenshot captured on timeout too — hung-runner evidence
    world7 = FakeWorld()

    def hang_launch(app_path, log_path):
        # runner starts, writes partial log, then hangs forever — never
        # reaches main loop, never errors
        for pid in world7.boot:
            if pid not in world7.alive:
                world7.alive.append(pid)
        with open(log_path, "w", encoding="utf-8") as f:
            f.write(open(FX_CRASH, encoding="utf-8").read())
        return None

    rep7 = bootcheck.verify(
        fake_app, timeout=1.0, out_dir=os.path.join(scratch, "h7"),
        screenshot=True, settle=0.0, poll_interval=0.02,
        launch_fn=hang_launch, pids_fn=world7.pids, kill_fn=world7.kill,
        screencapture_fn=world7.screencapture, sign_check_fn=lambda app: True)
    check(rep7.verdict == "FAIL" and rep7.timed_out,
          "H7a hung runner -> FAIL timed_out (got %s timed_out=%s)"
          % (rep7.verdict, rep7.timed_out))
    check(rep7.screenshot_path is not None,
          "H7b screenshot captured on timeout (hung-window evidence)")
    check(world7.killed == [40001],
          "H7c hung runner killed after timeout (killed=%s)" % (world7.killed,))

    # H6: signature gate — verify re-signs when the sign check fails
    sign_calls = []

    def fake_sign(app):
        sign_calls.append(app)
        return app

    world6 = FakeWorld()
    launch6 = make_fake_launch(FX_PASS, world6)
    rep6 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h6"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch6, pids_fn=world6.pids, kill_fn=world6.kill,
        sign_check_fn=lambda app: False, sign_fn=fake_sign)
    check(sign_calls == [fake_app],
          "H6 failing signature triggers the ad-hoc re-sign before launch")
    check(rep6.verdict == "PASS",
          "H6b boot proceeds after re-sign")

    # H9/H10: review I1 — pid-liveness gate, both directions
    def make_dying_launch(fixture, world, die_after):
        """Boot whose Mac_Runner dies silently die_after seconds after
        launch — no ERROR lines, no exit code visible at pgrep granularity."""
        def launch(app_path, log_path):
            def pump():
                shutil.copyfile(fixture, log_path)
            for pid in world.boot:
                if pid not in world.alive:
                    world.alive.append(pid)
            threading.Thread(target=pump, daemon=True).start()

            def die():
                time.sleep(die_after)
                for pid in list(world.boot):
                    if pid in world.alive:
                        world.alive.remove(pid)
            threading.Thread(target=die, daemon=True).start()
            return None
        return launch

    # H9: healthy log but the runner dies silently mid-window -> FAIL crash
    world9 = FakeWorld()
    launch9 = make_dying_launch(FX_PASS, world9, die_after=0.4)
    rep9 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h9"),
        screenshot=False, settle=1.0, poll_interval=0.02,
        launch_fn=launch9, pids_fn=world9.pids, kill_fn=world9.kill,
        sign_check_fn=lambda app: True)
    check(rep9.verdict == "FAIL",
          "H9a silent post-main-loop death -> FAIL despite clean log "
          "(got %s)" % rep9.verdict)
    check(rep9.runner_died is True,
          "H9b BootReport flags runner_died")
    check(rep9.failure_class == "crash-before-start",
          "H9c silent death with no error signature classifies "
          "crash-before-start (got %s)" % rep9.failure_class)
    check(rep9.entering_main_loop is True,
          "H9d log still shows main loop entry — the death is detected by "
          "liveness, never the log")

    # H10: runner stays alive through the whole window -> PASS preserved
    world10 = FakeWorld()
    launch10 = make_fake_launch(FX_PASS, world10)
    rep10 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h10"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch10, pids_fn=world10.pids, kill_fn=world10.kill,
        sign_check_fn=lambda app: True)
    check(rep10.verdict == "PASS" and rep10.runner_died is False,
          "H10 live runner + clean log still PASSes (got %s, died=%s)"
          % (rep10.verdict, rep10.runner_died))
    check(world10.killed == [40001],
          "H10b teardown kills the surviving boot pid")

    # H11: death WITH a GML error signature -> runtime class wins over crash
    world11 = FakeWorld()
    launch11 = make_dying_launch(FX_RUNTIME, world11, die_after=0.3)
    rep11 = bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h11"),
        screenshot=False, settle=0.6, poll_interval=0.02,
        launch_fn=launch11, pids_fn=world11.pids, kill_fn=world11.kill,
        sign_check_fn=lambda app: True)
    check(rep11.runner_died is True and rep11.failure_class == "runtime-GML-error",
          "H11 error-signature death classifies runtime-GML-error, not crash "
          "(precedence; got %s died=%s)" % (rep11.failure_class, rep11.runner_died))

    # H8: environment neutralization — prep_fn runs before launch, and the
    # default prep_env writes BOTH persistent-state keys for the bundle id
    prep_calls = []

    def fake_prep(app):
        prep_calls.append(app)
        return 'com.fake'

    world8 = FakeWorld()
    launch8 = make_fake_launch(FX_PASS, world8)
    bootcheck.verify(
        fake_app, timeout=10, out_dir=os.path.join(scratch, "h8"),
        screenshot=False, settle=0.0, poll_interval=0.02,
        launch_fn=launch8, pids_fn=world8.pids, kill_fn=world8.kill,
        sign_check_fn=lambda app: True, prep_fn=fake_prep)
    check(prep_calls == [fake_app],
          "H8a prep_fn invoked exactly once before launch")

    check(bootcheck.read_bundle_id(fake_app) is None,
          "H8b read_bundle_id None on plist-less bundle")
    plist_dir = os.path.join(fake_app, "Contents")
    import plistlib
    with open(os.path.join(plist_dir, "Info.plist"), "wb") as f:
        plistlib.dump({"CFBundleIdentifier": "com.voidstranger.recomp"}, f)
    check(bootcheck.read_bundle_id(fake_app) == "com.voidstranger.recomp",
          "H8c read_bundle_id parses CFBundleIdentifier")

    # H8d: the REAL prep_env writes both keys — verify against a scratch
    # bundle id and clean up after (never touch real app state in tests)
    import subprocess as _sp
    scratch_bid = "com.voidstranger.recomp.bootcheck-test"
    plistlib_target = os.path.join(plist_dir, "Info.plist")
    with open(plistlib_target, "wb") as f:
        plistlib.dump({"CFBundleIdentifier": scratch_bid}, f)
    got = bootcheck.prep_env(fake_app)
    readback = _sp.run(["defaults", "read", scratch_bid],
                       capture_output=True, text=True)
    check(got == scratch_bid and
          "ApplePersistenceIgnoreState = 1" in readback.stdout and
          "NSQuitAlwaysKeepsWindows = 0" in readback.stdout,
          "H8d prep_env writes both neutralization keys (fact #9)")
    _sp.run(["defaults", "delete", scratch_bid], capture_output=True)

    shutil.rmtree(scratch, ignore_errors=True)

    # ==================================================================
    print()
    for line in evidence:
        print(line)
    print()
    if failures:
        print("FAIL — %d failure(s), %d evidence lines" % (len(failures), len(evidence)))
        return 1
    print("PASS — evidence lines: %d, failures: 0" % len(evidence))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("harness error: %s" % exc)
        sys.exit(2)
