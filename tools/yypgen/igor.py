#!/usr/bin/env python3
"""Igor headless compile driver — anti-automation token writer, compile
runner, log parser.

Consumes:
  <project_dir>/          generated GameMaker project (one .yyp at its root)

Produces:
  compile(project_dir) -> CompileReport (gml_errors, other_errors, artifacts)
  compile_async(project_dir) -> CompileJob (backgrounded spawn + poll/wait)

Facts encoded here (controller-verified 2026-11-28, spike runs 3/4/5):

1. Igor invocation, exact flag set:
     Igor --project=<abs .yyp> --runtime=VM --rp=<runtime root>
          --uf=<user dir> --lf=<licence plist>
          --cache=<proj>/cache --temp=<fresh temp> --of=<output dir>
          --config=Default mac PackageZip
2. Anti-automation token: before EVERY compile, write file __YYGMS2__
   containing int32 little-endian SIGNED
   (unixtime + 51268 + random 0..99999) into BOTH the --temp dir AND the
   real user TMPDIR (getconf DARWIN_USER_TEMP_DIR — the process-env TMPDIR
   can be a per-process shim in bash-invoked contexts, so both are written).
3. Igor's exit code is unreliable: rc=1 is normal for a fully successful
   compile+package (post-artifact pscp copy-back crash, proven in spike
   run5). The verdict is the LOG: success requires markers
   'collapsing enums.' + 'SUCCESSFUL LOAD AND LINK TIME' present, zero GML
   errors, zero other errors, and the compiled artifact on disk.
   GML errors:      Error : gml_GlobalScript_<name>(<line>) : <msg>
                    Error : gml_Object_<obj>_<event>(<line>) : <msg>
   Packaging/other: Error: Could not parse: ...
                    Error : Could not find matching certificate ...
                    ...exited with non-zero status (N)
4. Compiles take 25-150s wall. compile_async spawns Igor detached
   (start_new_session) so the compile survives a parent harness kill;
   poll()/wait() expose the handle interface.
"""

import json
import os
import random
import re
import struct
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RUNTIME_VERSION = "runtime-2024.14.2.256"
RUNTIME_ROOT = os.path.join(
    "/Users/Shared/GameMakerStudio2/Cache/runtimes", RUNTIME_VERSION)
IGOR_BIN = os.path.join(RUNTIME_ROOT, "bin/igor/osx/arm64/Igor")
GMS2_USER_DIR = os.path.expanduser(
    "~/Library/Application Support/GameMakerStudio2/faboster_3390632")
LICENCE_PLIST = os.path.join(GMS2_USER_DIR, "licence.plist")

TOKEN_FILENAME = "__YYGMS2__"
TOKEN_BASE_OFFSET = 51268
TOKEN_RANDOM_SPAN = 100000

GML_ERROR_RE = re.compile(r"^Error : (gml_\S+)\((\d+)\) : (.*)$")
OTHER_ERROR_RES = [
    re.compile(r"^Error: "),
    re.compile(r"^Error : "),
    re.compile(r"exited with non-zero status"),
]
IFF_SAVE_RE = re.compile(r"^Saving IFF file\.\.\.\s+(\S+)\s*$", re.M)
REMOTE_INSTALL_RE = re.compile(r"^remote_install_path : (.+)$", re.M)

MARKER_COLLAPSING_ENUMS = "collapsing enums."
MARKER_LOAD_AND_LINK = "SUCCESSFUL LOAD AND LINK TIME"
MARKER_TERMINAL_COMPLETE = "Igor complete."


class IgorError(Exception):
    """Loud failure in driver setup or execution (not a compile verdict)."""


class ParsedLog:
    def __init__(self, path, gml_errors, other_errors, markers, game_zip,
                 install_dir):
        self.path = path
        self.gml_errors = gml_errors
        self.other_errors = other_errors
        self.markers = markers
        self.game_zip = game_zip
        self.install_dir = install_dir


class CompileReport:
    def __init__(self, **kw):
        self.success = kw.get("success", False)
        self.rc = kw.get("rc")
        self.log_path = kw.get("log_path")
        self.gml_errors = kw.get("gml_errors", [])
        self.other_errors = kw.get("other_errors", [])
        self.artifacts = kw.get("artifacts", {})
        self.markers = kw.get("markers", {})
        self.project_dir = kw.get("project_dir")
        self.started_at = kw.get("started_at")
        self.duration_s = kw.get("duration_s")
        self.error = kw.get("error")  # harness-level failure (timeout etc.), if any

    def summary(self):
        return ("success=%s rc=%s gml_errors=%d other_errors=%d artifacts=%s"
                % (self.success, self.rc, len(self.gml_errors),
                   len(self.other_errors), sorted(self.artifacts)))

    def to_dict(self):
        return {
            "success": self.success,
            "rc": self.rc,
            "log_path": self.log_path,
            "gml_errors": self.gml_errors,
            "other_errors": self.other_errors,
            "artifacts": self.artifacts,
            "markers": self.markers,
            "project_dir": self.project_dir,
            "started_at": self.started_at,
            "duration_s": self.duration_s,
            "error": self.error,
        }


# ----------------------------------------------------------------------
# per-OS compile backends
#
# macOS is the only probe-verified backend — every value below in MacBackend
# is spike-verified behavior (2026-11-28/29). WindowsBackend is a best-effort
# implementation from manual.gamemaker.io evidence with explicit
# PROBE-REQUIRED unknowns; LinuxBackend is a stub because the Linux target is
# remote-shaped (/device= contract unknown — phase-5 probe session).
# ----------------------------------------------------------------------


class MacBackend:
    name = "mac"
    target_tokens = ("mac", "PackageZip")
    artifact_suffix = ".app"
    options_subdir = "mac"
    display_name_key = "option_mac_display_name"

    def igor_binary(self, runtime_root):
        return os.path.join(runtime_root, "bin/igor/osx/arm64/Igor")

    def user_dir(self):
        return os.path.expanduser(GMS2_USER_DIR)

    def licence_file(self):
        return os.path.expanduser(LICENCE_PLIST)

    def extra_token_dirs(self):
        """Darwin-specific real user TMPDIR — the token contract was
        reverse-engineered on macOS (brief fact #2)."""
        try:
            real = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"],
                                  capture_output=True, text=True).stdout.strip()
        except Exception:
            real = ""
        return [real] if real else []

    def runtime_root(self):
        return RUNTIME_ROOT


class WindowsBackend:
    """Best-effort, NOT probe-verified. Evidence: manual.gamemaker.io
    'Building & Testing via Command Line'. Every PROBE-REQUIRED item must be
    confirmed in the first real Windows host session (phase 5) — treat the
    values as documentation-bearing hypotheses, not facts."""
    name = "windows"
    # manual examples: -- Windows PackageZip | PackageNsis (camelCase target)
    target_tokens = ("Windows", "PackageZip")
    artifact_suffix = ".exe"
    options_subdir = "windows"
    display_name_key = "option_windows_display_name"

    def igor_binary(self, runtime_root):
        # manual: Igor.exe lives under the runtime's igor bin dir; exact arch
        # subdir unverified — PROBE-REQUIRED (likely bin/igor/windows/x64/)
        return os.path.join(runtime_root, "bin/igor/windows/x64/Igor.exe")

    def user_dir(self):
        # PROBE-REQUIRED: manual documents the IDE must have been logged in
        # once; the user-dir LOCATION on Windows is unverified. Hypothesis:
        # %APPDATA%/GameMakerStudio2/<user>_<id> mirroring macOS shape.
        return os.path.join(os.environ.get("APPDATA", ""),
                            "GameMakerStudio2")

    def licence_file(self):
        # PROBE-REQUIRED: plist extension is mac-serialization-shaped;
        # Windows licence material format is unknown.
        return os.path.join(self.user_dir(), "licence.plist")

    def extra_token_dirs(self):
        # PROBE-REQUIRED: whether the __YYGMS2__ token contract exists at all
        # off-macOS. Hypothesis: %TEMP% only (no getconf equivalent).
        return []

    def runtime_root(self):
        # manual: C:\ProgramData\GameMakerStudio2\Cache\runtimes\
        return os.path.join(
            os.environ.get("ProgramData", "C:\\ProgramData"),
            "GameMakerStudio2", "Cache", "runtimes", RUNTIME_VERSION)


class LinuxBackend:
    """STUB — the Linux target is remote-shaped in GameMaker: '-- Linux
    Package' requires /device=[device_IDE_Name] naming an Ubuntu SSH target
    (manual evidence). Compiling Linux locally is not a documented path;
    phase 5 must probe the device contract on real infrastructure before
    this backend can compile anything."""
    name = "linux"
    target_tokens = ("Linux", "Package")
    artifact_suffix = ""
    options_subdir = "linux"
    display_name_key = "option_linux_display_name"

    def igor_binary(self, runtime_root):
        raise IgorError(
            "Linux compile is remote-shaped (/device= Ubuntu target) — "
            "phase-5 probe required; see docs/superpowers/specs/"
            "2026-11-29-phase4-multiplatform-readiness.md")

    def user_dir(self):
        raise IgorError("Linux backend stub — phase-5 probe required")

    def licence_file(self):
        raise IgorError("Linux backend stub — phase-5 probe required")

    def extra_token_dirs(self):
        return []

    def runtime_root(self):
        raise IgorError("Linux backend stub — phase-5 probe required")


BACKENDS = {"mac": MacBackend, "windows": WindowsBackend, "linux": LinuxBackend}


def get_backend(name=None):
    """Backend instance for a platform name; default mac (status quo)."""
    return BACKENDS[name or "mac"]()


# ----------------------------------------------------------------------
# anti-automation token
# ----------------------------------------------------------------------

def token_dirs(temp_dir, backend=None):
    """Every directory the token must land in: the --temp dir, backend-specific
    extra dirs (macOS: the REAL user TMPDIR via getconf DARWIN_USER_TEMP_DIR),
    and the process-env TMPDIR — deduped, order stable."""
    backend = backend or get_backend()
    dirs = []
    if temp_dir:
        dirs.append(temp_dir)
    for d in backend.extra_token_dirs():
        dirs.append(d)
    env_tmp = os.environ.get("TMPDIR")
    if env_tmp:
        dirs.append(env_tmp)
    deduped = []
    for d in dirs:
        if d not in deduped:
            deduped.append(d)
    return deduped


def write_token(directories, now=None):
    """Write the anti-automation token file into every directory.

    Token: int32 little-endian SIGNED of
    int(unixtime) + 51268 + random(0..99999). One blob per invocation —
    identical in every directory. Returns the written paths."""
    now = int(time.time()) if now is None else int(now)
    value = now + TOKEN_BASE_OFFSET + random.randint(0, TOKEN_RANDOM_SPAN - 1)
    blob = struct.pack("<i", value)
    written = []
    for d in directories:
        if not d:
            continue
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, TOKEN_FILENAME)
        with open(path, "wb") as f:
            f.write(blob)
        written.append(path)
    return written


# ----------------------------------------------------------------------
# log parser
# ----------------------------------------------------------------------

def parse_log(path):
    """Parse an Igor log file into a ParsedLog.

    gml_errors: [{'component', 'line', 'message', 'raw'}] for every
                `Error : gml_...(line) : msg` line.
    other_errors: verbatim lines starting `Error: `/`Error : ` that are NOT
                gml errors, plus any `exited with non-zero status` line.
    markers: {'collapsing_enums', 'load_and_link'} booleans.
    game_zip / install_dir: parsed paths (not existence-checked here).
    """
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()

    gml_errors = []
    other_errors = []
    for line in text.splitlines():
        stripped = line.strip()
        m = GML_ERROR_RE.match(stripped)
        if m:
            gml_errors.append({
                "component": m.group(1),
                "line": int(m.group(2)),
                "message": m.group(3).strip(),
                "raw": stripped,
            })
            continue
        if any(r.search(stripped) for r in OTHER_ERROR_RES):
            other_errors.append(stripped)

    markers = {
        "collapsing_enums": MARKER_COLLAPSING_ENUMS in text,
        "load_and_link": MARKER_LOAD_AND_LINK in text,
        "terminal_complete": MARKER_TERMINAL_COMPLETE in text,
    }
    m = IFF_SAVE_RE.search(text)
    game_zip = m.group(1) if m else None
    m = REMOTE_INSTALL_RE.search(text)
    install_dir = m.group(1).strip() if m else None
    return ParsedLog(path, gml_errors, other_errors, markers, game_zip,
                     install_dir)


def judge_success(parsed, artifact_exists):
    """The log is the verdict, never the rc (brief fact #3).

    success = both early compile markers AND the terminal completion marker
    ('Igor complete.') AND zero gml errors AND zero other errors AND the
    compiled artifact on disk.

    The terminal marker is load-bearing: both early markers and the
    'Saving IFF file' line land in the first third of the compile, so a log
    silently truncated after that point is otherwise indistinguishable from
    success — and would sign a STALE .app. 'Igor complete.' is printed even
    on the packaging-failure shape (spike run4), so it claims only that the
    compile ran to completion, never that packaging succeeded — packaging
    failures are still caught by other_errors."""
    return bool(
        parsed.markers.get("collapsing_enums")
        and parsed.markers.get("load_and_link")
        and parsed.markers.get("terminal_complete")
        and not parsed.gml_errors
        and not parsed.other_errors
        and artifact_exists
    )


# ----------------------------------------------------------------------
# command construction
# ----------------------------------------------------------------------

def resolve_project_file(project):
    """Accept a project dir (exactly one .yyp at its root) or a direct .yyp
    path. Loud error otherwise."""
    project = os.path.abspath(os.path.expanduser(str(project)))
    if os.path.isfile(project) and project.endswith(".yyp"):
        return project
    if os.path.isdir(project):
        yyps = sorted(f for f in os.listdir(project) if f.endswith(".yyp"))
        if len(yyps) == 1:
            return os.path.join(project, yyps[0])
        raise IgorError("expected exactly one .yyp in %s, found %d: %s"
                        % (project, len(yyps), yyps))
    raise IgorError("project path does not exist or is not a .yyp: %s" % project)


def resolve_igor_binary(runtime_root=None, backend=None):
    backend = backend or get_backend()
    root = runtime_root or RUNTIME_ROOT
    binary = backend.igor_binary(root)
    if not os.path.isfile(binary):
        raise IgorError("Igor binary missing: %s" % binary)
    return binary


def build_igor_command(project_dir, temp_dir, out_dir,
                       igor_path=None, runtime_root=None, backend=None):
    """The exact verbatim invocation (brief fact #1) for the backend's target.
    macOS default is byte-identical to the spike-proven invocation."""
    backend = backend or get_backend()
    yyp = resolve_project_file(project_dir)
    project_dir = os.path.dirname(yyp)
    root = runtime_root or RUNTIME_ROOT
    if igor_path:
        binary = igor_path
    else:
        binary = resolve_igor_binary(root, backend=backend)
    uf = os.path.expanduser(backend.user_dir())
    lf = os.path.expanduser(backend.licence_file())
    return [
        binary,
        "--project=" + yyp,
        "--runtime=VM",
        "--rp=" + root,
        "--uf=" + uf,
        "--lf=" + lf,
        "--cache=" + os.path.join(project_dir, "cache"),
        "--temp=" + temp_dir,
        "--of=" + out_dir,
        "--config=Default",
    ] + list(backend.target_tokens)


# ----------------------------------------------------------------------
# artifact extraction helpers
# ----------------------------------------------------------------------

def read_display_name(project_dir, backend=None):
    """The backend's display-name option from the project's
    options/<platform>/options_<platform>.yy (lenient GM json).
    None when absent/unparseable."""
    backend = backend or get_backend()
    opts = os.path.join(project_dir, "options", backend.options_subdir,
                        "options_%s.yy" % backend.options_subdir)
    if not os.path.isfile(opts):
        return None
    try:
        with open(opts, encoding="utf-8") as f:
            s = f.read()
        s = re.sub(r",(\s*[}\]])", r"\1", s)
        return json.loads(s).get(backend.display_name_key)
    except Exception:
        return None


def collect_artifacts(parsed, out_dir, project_dir, backend=None):
    """Existence-checked artifact paths. Keys: game_zip, install_dir, app."""
    backend = backend or get_backend()
    artifacts = {}
    game_zip = parsed.game_zip
    if game_zip and os.path.isfile(game_zip):
        artifacts["game_zip"] = game_zip
    elif out_dir and os.path.isdir(out_dir):
        zips = sorted(os.path.join(out_dir, f)
                      for f in os.listdir(out_dir) if f.endswith(".zip"))
        if zips:
            artifacts["game_zip"] = zips[0]
    install_dir = parsed.install_dir
    if install_dir:
        artifacts["install_dir"] = install_dir
        display = read_display_name(project_dir, backend=backend)
        if display:
            app = os.path.join(install_dir, display + backend.artifact_suffix)
            if os.path.isdir(app) or os.path.isfile(app):
                artifacts["app"] = app
    return artifacts


# ----------------------------------------------------------------------
# compile runner
# ----------------------------------------------------------------------

class CompileJob:
    """Backgrounded Igor spawn. poll() returns None while running, the
    CompileReport once finished. wait(timeout) blocks for the report."""

    def __init__(self, proc, log_path, log_file, project_dir, out_dir,
                 started_at, backend=None):
        self._proc = proc
        self._log_path = log_path
        self._log_file = log_file
        self._project_dir = project_dir
        self._out_dir = out_dir
        self._started_at = started_at
        self._backend = backend or get_backend()
        self._report = None
        # Igor spawns with start_new_session: it IS its process-group leader,
        # pgid == pid. Every child it forks (GMAssetCompiler, Application Oven)
        # inherits that group — group teardown is what kills them, never the
        # bare pid. Captured now: after death the pid can be recycled and
        # os.getpgid() on it is a race.
        self._pgid = proc.pid

    def kill_group(self, sig=9):
        """SIGKILL the whole process group — leader AND every orphaned child.
        Fallback to the bare pid only when the group lookup itself is gone
        (already torn down) — in that case there is nothing left to kill."""
        import signal as _signal
        try:
            os.killpg(self._pgid, sig)
            return "group"
        except ProcessLookupError:
            # group already gone: leader dead and no members left, nothing to do
            return "already-gone"
        except PermissionError:
            try:
                self._proc.send_signal(sig if sig else _signal.SIGKILL)
                return "pid-fallback"
            except (ProcessLookupError, PermissionError):
                return "already-gone"

    @property
    def log_path(self):
        return self._log_path

    @property
    def pid(self):
        return self._proc.pid

    def running(self):
        return self._proc.poll() is None

    def _build_report(self, rc, error=None):
        parsed = parse_log(self._log_path) if os.path.isfile(self._log_path) \
            else ParsedLog(self._log_path, [], [], {}, None, None)
        artifacts = collect_artifacts(parsed, self._out_dir, self._project_dir,
                                      backend=self._backend)
        success = judge_success(parsed, artifact_exists=bool(artifacts.get("game_zip")))
        if error:
            success = False
        return CompileReport(
            success=success,
            rc=rc,
            log_path=self._log_path,
            gml_errors=parsed.gml_errors,
            other_errors=parsed.other_errors,
            artifacts=artifacts,
            markers=parsed.markers,
            project_dir=self._project_dir,
            started_at=self._started_at,
            duration_s=time.time() - self._started_at,
            error=error,
        )

    def poll(self):
        if self._report is not None:
            return self._report
        rc = self._proc.poll()
        if rc is None:
            return None
        self._log_file.close()
        self._report = self._build_report(rc)
        return self._report

    def wait(self, timeout=None):
        if self._report is not None:
            return self._report
        try:
            rc = self._proc.wait(timeout=timeout)
            error = None
        except subprocess.TimeoutExpired:
            # teardown is the GROUP, never the bare pid: orphaned
            # GMAssetCompiler/Application Oven children share the session
            # group start_new_session created — signaling only Igor's pid
            # leaves them running.
            self.kill_group()
            rc = self._proc.wait()
            error = "compile killed after %.0fs timeout" % (timeout or 0)
        self._log_file.close()
        self._report = self._build_report(rc, error=error)
        return self._report


def default_work_dir():
    return os.path.join(REPO, "out", "igor")


def compile_async(project_dir, work_dir=None, igor_path=None,
                  runtime_root=None, igor_interpreter=None, backend=None):
    """Spawn Igor detached in the background. Returns a CompileJob.

    - fresh --temp dir per run (recreated), token written immediately before
      spawn into the temp dir AND the real user TMPDIR;
    - stdout+stderr captured to <work_dir>/igor.log;
    - start_new_session: the compile is its own process-group leader, so a
      harness kill of the parent driver does not take the compile down.
    """
    project_dir = os.path.dirname(resolve_project_file(project_dir))
    work_dir = work_dir or default_work_dir()
    temp_dir = os.path.join(work_dir, "temp")
    out_dir = os.path.join(work_dir, "out")
    cache_link = os.path.join(project_dir, "cache")

    # temp + out are per-run state: temp must be fresh for the token contract,
    # out accumulates a 1.1GB game.zip per compile if never cleaned.
    import shutil
    for d in (temp_dir, out_dir):
        if os.path.isdir(d):
            shutil.rmtree(d)
        os.makedirs(d)

    backend = backend or get_backend()
    argv = build_igor_command(project_dir, temp_dir, out_dir,
                              igor_path=igor_path, runtime_root=runtime_root,
                              backend=backend)
    if igor_interpreter:
        argv = [igor_interpreter] + argv

    write_token(token_dirs(temp_dir, backend=backend))

    log_path = os.path.join(work_dir, "igor.log")
    log_file = open(log_path, "w", encoding="utf-8")
    started_at = time.time()
    proc = subprocess.Popen(argv, stdout=log_file, stderr=subprocess.STDOUT,
                            start_new_session=True)
    return CompileJob(proc, log_path, log_file, project_dir, out_dir,
                      started_at, backend=backend)


def compile(project_dir, work_dir=None, timeout=900, **kw):
    """Blocking compile: spawn backgrounded, wait, return the CompileReport."""
    return compile_async(project_dir, work_dir=work_dir, **kw).wait(timeout=timeout)


def main(argv):
    """CLI: python3 igor.py <project_dir> [work_dir] — blocking compile,
    prints the verdict and writes igor-report.json into work_dir."""
    project_dir = argv[1] if len(argv) > 1 else os.path.join(REPO, "yyp")
    work_dir = argv[2] if len(argv) > 2 else None
    report = compile(project_dir, work_dir=work_dir)
    print(report.summary())
    if report.gml_errors:
        print("first gml errors:")
        for e in report.gml_errors[:10]:
            print("  %s(%d) : %s" % (e["component"], e["line"], e["message"]))
    if report.other_errors:
        print("other errors:")
        for e in report.other_errors[:10]:
            print("  " + e)
    if work_dir or True:
        wd = work_dir or default_work_dir()
        with open(os.path.join(wd, "igor-report.json"), "w", encoding="utf-8") as f:
            json.dump(report.to_dict(), f, indent=2)
            f.write("\n")
    return 0 if report.success else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
