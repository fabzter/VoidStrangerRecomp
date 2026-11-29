#!/usr/bin/env python3
"""Task 4 yypgen igor-driver + packaging test — token writer, compile runner,
log parser, ad-hoc re-sign, artifact collection, build_app pipeline chain.

Verifies tools/yypgen/igor.py + package.py + build_app.py:

  token writer (anti-automation token, brief fact #2):
  (t1) write_token writes a file named __YYGMS2__ of exactly 4 bytes;
  (t2) the bytes decode as int32 LITTLE-ENDIAN SIGNED to
       int(time.time()) + 51268 + random(0..99999) — freshness window math
       pinned against the write-time clock bracket;
  (t3) one invocation writes the SAME blob into every target dir;
  (t4) token_dirs() covers the --temp dir AND the real user TMPDIR
       (getconf DARWIN_USER_TEMP_DIR) AND the process-env TMPDIR, deduped;
  (t5) repeated writes overwrite (fresh token per compile);

  log parser (brief fact #3):
  (p1) success fixture: zero gml errors, zero other errors, both success
       markers present (collapsing enums. + SUCCESSFUL LOAD AND LINK TIME);
  (p2) gml fixture: every `Error : gml_...` line extracted, count equals the
       fixture's own count, records carry component/line/message;
  (p3) object-event form parsed: gml_Object_<obj>_<event>(line);
  (p4) second error shape: enum reference messages captured verbatim;
  (p5) packaging fixture: zero gml errors; both packaging error lines captured
       verbatim (Could not parse / Could not find matching certificate);
  (p6) gml fixture other_errors includes the GMAssetCompiler non-zero exit line;
  (p7) noise never misclassified: 'Final Compile...', Application Oven chatter,
       the pscp System.ArgumentException crash produce NO error entries;

  judgment (brief fact #3/#4 — igor rc is unreliable):
  (j1) success-shaped log + artifact present => success True even at rc=1
       (proven end-to-end in k1 with a fake igor exiting 1);
  (j2) clean log but artifact MISSING => success False;
  (j3) gml-error log => success False even with artifact present;
  (j4) packaging-error log => success False (other_errors non-empty);
  (j5) truncated log missing success markers => success False;
  (j6) terminal-completion required: a log with BOTH early success markers AND
       the game.zip-written line but truncated before 'Igor complete.' =>
       success False even with artifact present (silent-truncation false-green
       guard — a stale .app must never be signed);
  (j7) 'Igor complete.' is a parsed marker: present in both the success AND
       the packaging-failure fixtures (run4 proves the marker is not a
       packaging-success claim — the other-errors list still kills that verdict);

  command construction (brief fact #1, verbatim):
  (c1) exact argv: binary, --project=<abs .yyp>, --runtime=VM, --rp, --uf, --lf,
       --cache=<proj>/cache, --temp, --of, --config=Default, mac PackageZip;
  (c2) project resolution: dir with exactly one .yyp resolves; direct .yyp
       path accepted; zero or multiple .yyp => loud error;

  compile runner (k) — real subprocess spawn of a FAKE igor (never the real
  one; pure runner integration, no compile):
  (k1) fake igor emitting the success shape and exiting 1 yields a
       CompileReport with success True, rc==1, zero gml errors, log captured,
       game_zip artifact recorded;
  (k2) fresh token written into the run temp dir AND the user tmpdir;
  (k3) job.poll() returns None while the fake is still sleeping, then the
       report after completion — the backgrounded/poll interface exists;
  (k4) report carries gml_errors/other_errors/artifacts keys per contract;
  (k5) second compile cleans stale artifacts from out/ before spawn;
  (k6) wait(timeout) kills the WHOLE process group: a fake igor that spawns an
       orphaned sleeper child leaves no surviving child after timeout teardown
       (start_new_session puts children in the session group — the group is
       what must be signaled);

  packaging (g):
  (g1) find_app resolves <install_root>/<name>/<DisplayName>.app using the
       display name and ignores junk apps (${project_name}.app, YoYo Runner);
  (g2) resolve_display_name reads option_mac_display_name from the project's
       options/mac/options_mac.yy (lenient GM json);
  (g3) sign_app ad-hoc re-signs a real cc-compiled fake .app: strict verify
       FAILS before, PASSES after `codesign --force --deep --sign -`;
  (g4) collect_and_sign end-to-end on a fixture install tree returns the
       signed .app path; dest_dir copies the bundle;
  (g5) signing a nonexistent/malformed app raises loudly;

  build_app chain (b) — injected fakes, no compile:
  (b1) run_pipeline calls generate -> compile -> collect in order and returns
       the signed app path;
  (b2) a failed compile report short-circuits: collect never called, pipeline
       reports failure.

Plain-python asserts run as a script (test_yypgen_scaffold.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_igor.py
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

FIXTURES = os.path.join(REPO, "tools", "tests", "fixtures")
FX_SUCCESS = os.path.join(FIXTURES, "igor-log-success.log")
FX_GML = os.path.join(FIXTURES, "igor-log-gml-errors.log")
FX_PKG = os.path.join(FIXTURES, "igor-log-packaging-errors.log")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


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
        import igor
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/igor.py: %s" % exc)
        return 1
    try:
        import package
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/package.py: %s" % exc)
        return 1
    try:
        import build_app
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/build_app.py: %s" % exc)
        return 1

    tmp = tempfile.mkdtemp(prefix="igor-test-")

    # ==================================================================
    # token writer
    # ==================================================================
    d1 = os.path.join(tmp, "tok1")
    d2 = os.path.join(tmp, "tok2")
    os.makedirs(d1)
    os.makedirs(d2)

    before = int(time.time())
    written = igor.write_token([d1, d2])
    after = int(time.time())

    p1 = os.path.join(d1, "__YYGMS2__")
    p2 = os.path.join(d2, "__YYGMS2__")
    check(os.path.isfile(p1) and os.path.isfile(p2),
          "(t1) __YYGMS2__ written into every target dir")
    check(isinstance(written, (list, tuple)) and len(written) == 2,
          "(t1) write_token returns the written paths (got %r)" % (written,))

    blob1 = open(p1, "rb").read()
    blob2 = open(p2, "rb").read()
    check(len(blob1) == 4,
          "(t1) token file is exactly 4 bytes (got %d)" % len(blob1))
    check(blob1 == blob2,
          "(t3) same blob in every target dir for one invocation")

    value = struct.unpack("<i", blob1)[0]
    lo = before + 51268
    hi = after + 51268 + 99999
    check(lo <= value <= hi,
          "(t2) token decodes as int32 LE signed in freshness window "
          "[%d..%d] (got %d)" % (lo, hi, value))
    check(value > 0,
          "(t2) token positive when decoded as SIGNED int32 (got %d)" % value)

    # (t5) overwrite freshness
    igor.write_token([d1])
    blob1b = open(p1, "rb").read()
    check(len(blob1b) == 4 and struct.unpack("<i", blob1b)[0] >= lo,
          "(t5) repeated write overwrites with a fresh valid token")

    # (t4) token_dirs coverage
    dirs = igor.token_dirs(os.path.join(tmp, "run-temp"))
    try:
        real_tmp = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"],
                                  capture_output=True, text=True).stdout.strip()
    except Exception:
        real_tmp = None
    check(os.path.join(tmp, "run-temp") in dirs,
          "(t4) token_dirs includes the --temp dir")
    check(real_tmp is None or real_tmp in dirs,
          "(t4) token_dirs includes the real user TMPDIR (%s)" % real_tmp)
    env_tmp = os.environ.get("TMPDIR")
    check(not env_tmp or env_tmp in dirs,
          "(t4) token_dirs includes the process-env TMPDIR (%s)" % env_tmp)
    check(len(dirs) == len(set(dirs)),
          "(t4) token_dirs deduped (%r)" % (dirs,))

    # ==================================================================
    # log parser
    # ==================================================================
    parsed_success = igor.parse_log(FX_SUCCESS)
    parsed_gml = igor.parse_log(FX_GML)
    parsed_pkg = igor.parse_log(FX_PKG)

    check(len(parsed_success.gml_errors) == 0,
          "(p1) success fixture: zero gml errors (got %d)"
          % len(parsed_success.gml_errors))
    check(len(parsed_success.other_errors) == 0,
          "(p1) success fixture: zero other errors (got %d: %r)"
          % (len(parsed_success.other_errors), parsed_success.other_errors[:3]))
    check(parsed_success.markers.get("collapsing_enums") is True,
          "(p1) success fixture: 'collapsing enums.' marker present")
    check(parsed_success.markers.get("load_and_link") is True,
          "(p1) success fixture: 'SUCCESSFUL LOAD AND LINK TIME' marker present")

    fx_gml_text = read(FX_GML)
    expect_gml_count = len(re.findall(r"(?m)^Error : gml_", fx_gml_text))
    check(len(parsed_gml.gml_errors) == expect_gml_count,
          "(p2) gml fixture: all %d gml error lines extracted (got %d)"
          % (expect_gml_count, len(parsed_gml.gml_errors)))
    check(expect_gml_count > 20,
          "(p2) gml fixture itself carries a substantial corpus (%d lines)"
          % expect_gml_count)

    first = parsed_gml.gml_errors[0] if parsed_gml.gml_errors else {}
    check(first.get("component") == "gml_GlobalScript_scr_lev_check_sgm3",
          "(p2) first gml error component exact (got %r)" % first.get("component"))
    check(first.get("line") == 43,
          "(p2) first gml error line number int 43 (got %r)" % first.get("line"))
    check(first.get("message") == 'enum "UnknownEnum" has already been defined',
          "(p2) first gml error message verbatim (got %r)" % first.get("message"))

    obj_errs = [e for e in parsed_gml.gml_errors
                if e.get("component") == "gml_Object_obj_npc_failure_006_Create_0"]
    check(len(obj_errs) == 1 and obj_errs[0].get("line") == 34,
          "(p3) object-event form parsed: obj_npc_failure_006 Create_0 line 34 "
          "(got %r)" % (obj_errs[:1],))

    ref_errs = [e for e in parsed_gml.gml_errors
                if "enum reference" in (e.get("message") or "")]
    check(len(ref_errs) > 0 and
          any(e["message"] == "enum reference 'Value_13' does not exist in 'UnknownEnum'"
              for e in ref_errs),
          "(p4) enum-reference error shape captured verbatim (%d such errors)"
          % len(ref_errs))

    check(len(parsed_pkg.gml_errors) == 0,
          "(p5) packaging fixture: zero gml errors (got %d)"
          % len(parsed_pkg.gml_errors))
    pkg_others = parsed_pkg.other_errors
    check("Error: Could not parse: ${project_name}.  Try single-quoting it." in pkg_others,
          "(p5) packaging fixture: 'Could not parse' line captured verbatim")
    check("Error : Could not find matching certificate for Developer ID Application:, "
          "please check your 'Signing Identifier' in your macOS Options" in pkg_others,
          "(p5) packaging fixture: certificate line captured verbatim")

    check(any("exited with non-zero status" in e for e in parsed_gml.other_errors),
          "(p6) gml fixture: GMAssetCompiler non-zero exit line in other_errors "
          "(got %r)" % (parsed_gml.other_errors[:3],))

    all_success_lines = read(FX_SUCCESS)
    check("Final Compile" in all_success_lines and len(parsed_success.other_errors) == 0,
          "(p7) 'Final Compile...' / Application Oven / pscp noise never "
          "misclassified as errors in success log")

    # ==================================================================
    # judgment
    # ==================================================================
    check(igor.judge_success(parsed_success, artifact_exists=True) is True,
          "(j1) success-shaped log + artifact present => success")
    check(igor.judge_success(parsed_success, artifact_exists=False) is False,
          "(j2) clean log but artifact missing => no success")
    check(igor.judge_success(parsed_gml, artifact_exists=True) is False,
          "(j3) gml-error log => no success even with artifact present")
    check(igor.judge_success(parsed_pkg, artifact_exists=True) is False,
          "(j4) packaging-error log => no success (other errors present)")

    trunc = os.path.join(tmp, "trunc.log")
    with open(trunc, "w", encoding="utf-8") as f:
        f.write("Setting up the Asset compiler\nFound Project Format 2\n")
    parsed_trunc = igor.parse_log(trunc)
    check(igor.judge_success(parsed_trunc, artifact_exists=True) is False,
          "(j5) truncated log missing success markers => no success")

    FX_TRUNC = os.path.join(FIXTURES, "igor-log-truncated-after-iff.log")
    parsed_falsegreen = igor.parse_log(FX_TRUNC)
    check(parsed_falsegreen.markers.get("collapsing_enums") is True
          and parsed_falsegreen.markers.get("load_and_link") is True
          and parsed_falsegreen.game_zip is not None
          and len(parsed_falsegreen.gml_errors) == 0
          and len(parsed_falsegreen.other_errors) == 0,
          "(j6) fixture shape: the truncated log carries BOTH early markers, "
          "the IFF-written line and zero errors — the false-green shape itself "
          "(any pass here means the fixture doesn't test what it claims)")
    check(parsed_falsegreen.markers.get("terminal_complete") is not True,
          "(j6) truncated fixture lacks the terminal completion marker")
    check(igor.judge_success(parsed_falsegreen, artifact_exists=True) is False,
          "(j6) truncated-after-IFF log => NO success even with artifact present "
          "— a stale .app must never be signed")
    check(parsed_success.markers.get("terminal_complete") is True,
          "(j7) success fixture carries the terminal completion marker")
    check(parsed_pkg.markers.get("terminal_complete") is True,
          "(j7) packaging-failure fixture ALSO carries it — the marker alone is "
          "not a packaging-success claim (other_errors still kill that verdict)")
    check(igor.judge_success(parsed_pkg, artifact_exists=True) is False,
          "(j7) packaging-error log with terminal marker still fails the verdict")

    # ==================================================================
    # command construction
    # ==================================================================
    projfix = os.path.join(tmp, "proj")
    os.makedirs(projfix)
    yyp_path = os.path.join(projfix, "void_stranger.yyp")
    with open(yyp_path, "w", encoding="utf-8") as f:
        f.write("{}\n")
    tempfix = os.path.join(tmp, "run-temp")
    outfix = os.path.join(tmp, "run-out")
    os.makedirs(tempfix)
    os.makedirs(outfix)

    argv = igor.build_igor_command(projfix, tempfix, outfix)
    rp = "/Users/Shared/GameMakerStudio2/Cache/runtimes/runtime-2024.14.2.255"
    uf = os.path.expanduser("~/Library/Application Support/GameMakerStudio2/faboster_3390632")
    lf = os.path.join(uf, "licence.plist")
    expected = [
        os.path.join(rp, "bin/igor/osx/arm64/Igor"),
        "--project=" + os.path.join(projfix, "void_stranger.yyp"),
        "--runtime=VM",
        "--rp=" + rp,
        "--uf=" + uf,
        "--lf=" + lf,
        "--cache=" + os.path.join(projfix, "cache"),
        "--temp=" + tempfix,
        "--of=" + outfix,
        "--config=Default",
        "mac",
        "PackageZip",
    ]
    check(argv == expected,
          "(c1) exact igor argv verbatim\n  expected %r\n  got      %r"
          % (expected, argv))

    check(igor.resolve_project_file(projfix) == yyp_path,
          "(c2) dir with exactly one .yyp resolves")
    check(igor.resolve_project_file(yyp_path) == yyp_path,
          "(c2) direct .yyp file path accepted")

    projmulti = os.path.join(tmp, "projmulti")
    os.makedirs(projmulti)
    for n in ("a.yyp", "b.yyp"):
        with open(os.path.join(projmulti, n), "w") as f:
            f.write("{}\n")
    projempty = os.path.join(tmp, "projempty")
    os.makedirs(projempty)
    multi_raises = empty_raises = False
    try:
        igor.resolve_project_file(projmulti)
    except Exception:
        multi_raises = True
    try:
        igor.resolve_project_file(projempty)
    except Exception:
        empty_raises = True
    check(multi_raises, "(c2) multiple .yyp in dir => loud error")
    check(empty_raises, "(c2) zero .yyp in dir => loud error")

    # ==================================================================
    # compile runner — fake igor, real subprocess spawn
    # ==================================================================
    fake_dir = os.path.join(tmp, "fakeigor")
    os.makedirs(fake_dir)
    fake_script = os.path.join(fake_dir, "fake-igor.py")
    success_shape = (
        "Setting up the Asset compiler\n"
        "Found Project Format 2\n"
        "+++ GMSC serialisation:  SUCCESSFUL LOAD AND LINK TIME: 2500.0ms\n"
        "Success\n"
        "Release build\n"
        "remote_install_path : {install}\n"
        "Compile Scripts...finished.\n"
        "Global scripts...finished.\n"
        "collapsing enums.\n"
        "Final Compile...Final Compile finished.\n"
        "Igor complete.\n"
    )
    installfix = os.path.join(tmp, "gm_mac", "void_stranger")
    os.makedirs(installfix)
    with open(fake_script, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n")
        f.write("import os, sys, time\n")
        f.write("out = temp = None\n")
        f.write("for a in sys.argv[1:]:\n")
        f.write("    if a.startswith('--of='): out = a[len('--of='):]\n")
        f.write("    if a.startswith('--temp='): temp = a[len('--temp='):]\n")
        f.write("time.sleep(2)\n")
        f.write("sys.stdout.write(%r)\n" % success_shape.replace("{install}", installfix))
        f.write("sys.stdout.flush()\n")
        f.write("if out:\n")
        f.write("    os.makedirs(out, exist_ok=True)\n")
        f.write("    open(os.path.join(out, 'game.zip'), 'wb').write(b'zip')\n")
        f.write("sys.exit(1)\n")

    workfix = os.path.join(tmp, "work")
    job = igor.compile_async(projfix, work_dir=workfix, igor_path=fake_script,
                             igor_interpreter=sys.executable)
    check(hasattr(job, "poll") and hasattr(job, "wait") and hasattr(job, "running"),
          "(k4) compile_async returns a job handle with poll/wait/running")
    time.sleep(0.3)
    still = job.poll()
    check(still is None and job.running(),
          "(k3) poll() returns None while the compile is still running")
    report = job.wait(timeout=60)
    check(not job.running() and job.poll() is report,
          "(k3) after completion poll() returns the cached report")

    check(report.rc == 1,
          "(k1) fake igor rc=1 captured verbatim (got %r)" % report.rc)
    check(report.success is True,
          "(k1)+(j1) success-shaped log + artifact => success True despite rc=1")
    check(len(report.gml_errors) == 0,
          "(k1) zero gml errors in report")
    check(os.path.isfile(report.log_path) and os.path.getsize(report.log_path) > 0,
          "(k1) igor stdout captured to log file (%s)" % report.log_path)
    check(isinstance(report.artifacts, dict)
          and report.artifacts.get("game_zip", "").endswith("game.zip")
          and os.path.isfile(report.artifacts["game_zip"]),
          "(k1) artifacts dict carries existing game.zip (got %r)"
          % (report.artifacts,))
    check(report.artifacts.get("install_dir") == installfix,
          "(k1) artifacts carry remote_install_path parse (got %r)"
          % (report.artifacts.get("install_dir"),))
    check(hasattr(report, "gml_errors") and hasattr(report, "other_errors")
          and hasattr(report, "artifacts"),
          "(k4) CompileReport carries gml_errors/other_errors/artifacts keys")

    run_temp_token = os.path.join(workfix, "temp", "__YYGMS2__")
    check(os.path.isfile(run_temp_token),
          "(k2) token written into the fresh --temp dir before compile")
    if real_tmp:
        user_token = os.path.join(real_tmp, "__YYGMS2__")
        check(os.path.isfile(user_token) and len(open(user_token, "rb").read()) == 4,
              "(k2) token written into the real user TMPDIR (%s)" % user_token)
        if os.path.isfile(run_temp_token) and os.path.isfile(user_token):
            check(open(run_temp_token, "rb").read() == open(user_token, "rb").read(),
                  "(k2) temp-dir token and user-tmpdir token identical per compile")

    # regression: a second run must clean BOTH temp and out (brief fact: temp
    # is fresh per run; out/ accumulates 1.1GB game.zips across runs otherwise)
    stale = os.path.join(workfix, "out", "stale-game.zip")
    os.makedirs(os.path.join(workfix, "out"), exist_ok=True)
    with open(stale, "wb") as f:
        f.write(b"stale")
    job2 = igor.compile_async(projfix, work_dir=workfix, igor_path=fake_script,
                              igor_interpreter=sys.executable)
    check(not os.path.exists(stale),
          "(k5) second compile cleans stale artifacts from out/ before spawn")
    report2 = job2.wait(timeout=60)
    check(report2.success is True and os.path.isfile(report2.artifacts.get("game_zip", "")),
          "(k5) second compile run also produces a fresh game.zip")
    check(len([f for f in os.listdir(os.path.join(workfix, "out")) if f.endswith(".zip")]) == 1,
          "(k5) exactly one zip in out/ after two runs (got %r)"
          % sorted(os.listdir(os.path.join(workfix, "out"))))

    # (k6) timeout teardown must kill the whole process GROUP — a fake igor
    # spawning a detached sleeper child must leave no orphans behind.
    orphan_script = os.path.join(fake_dir, "fake-igor-orphan.py")
    child_pid_file = os.path.join(fake_dir, "child.pid")
    if os.path.exists(child_pid_file):
        os.unlink(child_pid_file)
    with open(orphan_script, "w", encoding="utf-8") as f:
        f.write("#!/usr/bin/env python3\n")
        f.write("import subprocess, sys, time\n")
        # detached-in-group child: same process group (no new session), sleeping forever
        f.write("child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n")
        f.write("open(%r, 'w').write(str(child.pid))\n" % child_pid_file)
        f.write("time.sleep(600)\n")
    work_orphan = os.path.join(tmp, "work-orphan")
    job3 = igor.compile_async(projfix, work_dir=work_orphan, igor_path=orphan_script,
                              igor_interpreter=sys.executable)
    # give the child time to spawn and record its pid
    child_pid = None
    for _ in range(100):
        if os.path.exists(child_pid_file):
            try:
                child_pid = int(open(child_pid_file).read().strip())
                break
            except ValueError:
                pass
        time.sleep(0.05)
    check(child_pid is not None,
          "(k6) fixture: orphan sleeper child spawned and pid recorded (got %r)" % child_pid)

    def pid_alive(pid):
        if pid is None:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        # zombie children of our own process report alive to kill(pid, 0);
        # treat zombies as dead — they are reaped/defunct, not running work
        try:
            with open("/proc/%s/stat" % pid) as zf:
                return zf.read().split()[2] != "Z"
        except Exception:
            pass
        try:
            ps = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                capture_output=True, text=True)
            return not ps.stdout.strip().startswith("Z")
        except Exception:
            return True

    check(child_pid is not None and pid_alive(child_pid),
          "(k6) fixture: orphan child is alive before the timeout fires")
    report3 = job3.wait(timeout=3)
    check(report3.error is not None and "timeout" in str(report3.error),
          "(k6) timeout teardown engaged (error=%r)" % (report3.error,))
    check(report3.success is False,
          "(k6) a killed compile never reports success")
    # allow a moment for group teardown to propagate, then verify
    time.sleep(0.5)
    leader_alive = pid_alive(job3.pid)
    child_still = pid_alive(child_pid)
    check(not leader_alive and not child_still,
          "(k6) process-group kill: neither leader (alive=%r) nor orphan child "
          "(alive=%r) survives the timeout teardown" % (leader_alive, child_still))

    # ==================================================================
    # packaging
    # ==================================================================
    # (g2) display name resolution from project options
    opts_dir = os.path.join(projfix, "options", "mac")
    os.makedirs(opts_dir, exist_ok=True)
    with open(os.path.join(opts_dir, "options_mac.yy"), "w", encoding="utf-8") as f:
        json.dump({"option_mac_display_name": "Void Stranger",
                   "resourceType": "GMMacOptions"}, f)
    check(package.resolve_display_name(projfix) == "Void Stranger",
          "(g2) display name resolved from options_mac.yy (got %r)"
          % package.resolve_display_name(projfix))

    # (g1) find_app with junk apps present
    appfix = os.path.join(installfix, "Void Stranger.app", "Contents")
    os.makedirs(appfix)
    os.makedirs(os.path.join(installfix, "${project_name}.app"))
    os.makedirs(os.path.join(installfix, "YoYo Runner.app"))
    found = package.find_app(installfix, "Void Stranger")
    check(found == os.path.join(installfix, "Void Stranger.app"),
          "(g1) find_app resolves the display-named .app, junk ignored (got %r)" % found)
    find_raises = False
    try:
        package.find_app(installfix, "Nonexistent Game")
    except Exception:
        find_raises = True
    check(find_raises, "(g1) find_app raises loudly when the .app is absent")

    # (g3) sign_app on a real cc-compiled fake .app
    fake_app = os.path.join(tmp, "Fake.app")
    macos_dir = os.path.join(fake_app, "Contents", "MacOS")
    os.makedirs(macos_dir)
    exe = os.path.join(macos_dir, "Fake")
    cc = subprocess.run(["cc", "-x", "c", "-o", exe, "-"],
                        input="int main(){return 0;}\n",
                        capture_output=True, text=True)
    check(cc.returncode == 0 and os.path.isfile(exe),
          "(g3) fixture: cc-compiled real Mach-O executable (rc=%d)" % cc.returncode)
    with open(os.path.join(fake_app, "Contents", "Info.plist"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<plist version="1.0"><dict>'
                '<key>CFBundleExecutable</key><string>Fake</string>'
                '<key>CFBundleIdentifier</key><string>com.test.fake</string>'
                '<key>CFBundlePackageType</key><string>APPL</string>'
                '</dict></plist>\n')

    def strict_verify(app):
        return subprocess.run(
            ["codesign", "--verify", "--deep", "--strict", app],
            capture_output=True, text=True).returncode == 0

    pre_signed = strict_verify(fake_app)
    try:
        signed_path = package.sign_app(fake_app)
        sign_raised = False
    except Exception as exc:
        sign_raised = True
        signed_path = None
        bad("(g3) sign_app raised unexpectedly: %r" % exc)
    check(not sign_raised and signed_path == fake_app,
          "(g3) sign_app returns the app path")
    check(not pre_signed and strict_verify(fake_app),
          "(g3) strict verify FAILS before (%r) and PASSES after ad-hoc re-sign"
          % pre_signed)

    # (g4) collect_and_sign end-to-end on fixture install tree
    app_exe_dir = os.path.join(installfix, "Void Stranger.app", "Contents", "MacOS")
    os.makedirs(app_exe_dir, exist_ok=True)
    subprocess.run(["cc", "-x", "c", "-o", os.path.join(app_exe_dir, "Void Stranger"), "-"],
                   input="int main(){return 0;}\n", capture_output=True, text=True)
    with open(os.path.join(installfix, "Void Stranger.app", "Contents", "Info.plist"),
              "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<plist version="1.0"><dict>'
                '<key>CFBundleExecutable</key><string>Void Stranger</string>'
                '<key>CFBundleIdentifier</key><string>com.voidstranger.recomp</string>'
                '<key>CFBundlePackageType</key><string>APPL</string>'
                '</dict></plist>\n')
    try:
        collected = package.collect_and_sign(
            name="void_stranger", project_dir=projfix,
            install_root=os.path.join(tmp, "gm_mac"))
        collect_raised = False
    except Exception as exc:
        collect_raised = True
        collected = None
        bad("(g4) collect_and_sign raised unexpectedly: %r" % exc)
    check(not collect_raised and collected == os.path.join(installfix, "Void Stranger.app"),
          "(g4) collect_and_sign returns the signed .app path (got %r)" % collected)
    check(collected is not None and strict_verify(collected),
          "(g4) collected app passes codesign --verify --deep --strict")

    destfix = os.path.join(tmp, "collected")
    try:
        copied = package.collect_and_sign(
            name="void_stranger", project_dir=projfix,
            install_root=os.path.join(tmp, "gm_mac"), dest_dir=destfix)
        copy_raised = False
    except Exception as exc:
        copy_raised = True
        copied = None
        bad("(g4) collect_and_sign dest_dir raised unexpectedly: %r" % exc)
    check(not copy_raised and copied is not None
          and copied.startswith(destfix) and os.path.isdir(copied)
          and strict_verify(copied),
          "(g4) dest_dir copies the signed bundle (got %r)" % copied)

    # (g5) loud failure on garbage
    sign_garbage_raises = False
    try:
        package.sign_app(os.path.join(tmp, "does-not-exist.app"))
    except Exception:
        sign_garbage_raises = True
    check(sign_garbage_raises, "(g5) signing a nonexistent app raises loudly")

    # ==================================================================
    # build_app chain — injected fakes
    # ==================================================================
    calls = []
    app_path_fake = os.path.join(installfix, "Void Stranger.app")

    def fake_generate(outdir=None):
        calls.append(("generate", outdir))
        return {"unmapped": []}

    def fake_compile(project_dir, work_dir=None, **kw):
        calls.append(("compile", project_dir))
        rpt = igor.parse_log(FX_SUCCESS)

        class R:
            pass
        r = R()
        r.success = True
        r.gml_errors = []
        r.other_errors = []
        r.artifacts = {}
        r.rc = 1
        r.log_path = FX_SUCCESS
        return r

    def fake_collect(name="void_stranger", **kw):
        calls.append(("collect", name))
        return app_path_fake

    result = build_app.run_pipeline(projfix, work_dir=workfix,
                                    generate_fn=fake_generate,
                                    compile_fn=fake_compile,
                                    collect_fn=fake_collect)
    order = [c[0] for c in calls]
    check(order == ["generate", "compile", "collect"],
          "(b1) pipeline chains generate -> compile -> collect in order (got %r)" % order)
    check(isinstance(result, dict) and result.get("app_path") == app_path_fake,
          "(b1) pipeline returns the signed app path (got %r)"
          % (result.get("app_path") if isinstance(result, dict) else result,))
    check(isinstance(result, dict) and result.get("success") is True,
          "(b1) pipeline reports success")

    calls2 = []

    def fake_compile_fail(project_dir, work_dir=None, **kw):
        calls2.append(("compile", project_dir))

        class R:
            pass
        r = R()
        r.success = False
        r.gml_errors = [{"component": "gml_X", "line": 1, "message": "boom"}]
        r.other_errors = []
        r.artifacts = {}
        r.rc = 1
        r.log_path = FX_GML
        return r

    def fake_collect_never(name="void_stranger", **kw):
        calls2.append(("collect", name))
        return app_path_fake

    result2 = build_app.run_pipeline(projfix, work_dir=workfix,
                                     generate_fn=fake_generate,
                                     compile_fn=fake_compile_fail,
                                     collect_fn=fake_collect_never)
    order2 = [c[0] for c in calls2]
    check("collect" not in order2,
          "(b2) failed compile short-circuits: collect never called (got %r)" % order2)
    check(isinstance(result2, dict) and result2.get("success") is False,
          "(b2) pipeline reports failure on compile errors")

    # (b3) final-fixwave M1: a generation report carrying unmapped entries is a
    # pipeline FAILURE — content silently absent from the artifact must never
    # exit 0. Fail-fast: compile never even starts (a compile of incomplete
    # content is wasted minutes).
    calls3 = []

    def fake_generate_unmapped(outdir=None):
        calls3.append(("generate", outdir))
        return {"unmapped": [{"kind": "script", "file": "gml_GlobalScript_scr_x.gml",
                              "why": "no scaffold script dir matches"}]}

    def fake_compile_never3(project_dir, work_dir=None, **kw):
        calls3.append(("compile", project_dir))

        class R:
            pass
        r = R()
        r.success = True
        r.gml_errors = []
        r.other_errors = []
        r.artifacts = {}
        r.rc = 0
        r.log_path = FX_SUCCESS
        return r

    def fake_collect_never3(name="void_stranger", **kw):
        calls3.append(("collect", name))
        return app_path_fake

    result3 = build_app.run_pipeline(projfix, work_dir=workfix,
                                     generate_fn=fake_generate_unmapped,
                                     compile_fn=fake_compile_never3,
                                     collect_fn=fake_collect_never3)
    order3 = [c[0] for c in calls3]
    check("compile" not in order3 and "collect" not in order3,
          "(b3) unmapped generation entries fail fast: compile+collect never run (got %r)" % order3)
    check(isinstance(result3, dict) and result3.get("success") is False,
          "(b3) pipeline reports failure on unmapped entries")
    check(isinstance(result3, dict) and result3.get("error") and "unmapped" in str(result3["error"]),
          "(b3) failure error names the unmapped entries (got %r)"
          % (result3.get("error") if isinstance(result3, dict) else result3,))
    check(isinstance(result3, dict) and result3.get("unmapped_count") == 1,
          "(b3) report carries the unmapped entry count (got %r)"
          % (result3.get("unmapped_count") if isinstance(result3, dict) else result3,))

    # (b4) inverse control: empty unmapped still succeeds (b1 already proves
    # this, but pin the explicit empty-list case against the new gate)
    calls4 = []
    result4 = build_app.run_pipeline(projfix, work_dir=workfix,
                                     generate_fn=fake_generate,
                                     compile_fn=fake_compile,
                                     collect_fn=fake_collect)
    check(isinstance(result4, dict) and result4.get("success") is True,
          "(b4) empty unmapped list keeps the pipeline green (control)")

    shutil.rmtree(tmp, ignore_errors=True)

    # ------------------------------------------------------------------
    for line in evidence:
        print(line)
    print()
    if failures:
        print("FAILED: %d check(s)" % len(failures))
        for f in failures:
            print("  - " + f)
        return 1
    print("PASS: all checks green (%d evidence lines)" % len(evidence))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("harness error: %s" % exc)
        sys.exit(2)
