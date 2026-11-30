#!/usr/bin/env python3
"""Packaging pipeline — ad-hoc re-sign + artifact collection.

Consumes:
  ~/gamemakerstudio2/GM_MAC/<name>/<DisplayName>.app   Igor output artifact
  <project_dir>/options/mac/options_mac.yy             display name source

Produces:
  sign_app(app_path) -> same path, ad-hoc re-signed
  collect_and_sign(name='void_stranger') -> Path of the signed .app

Facts encoded here (controller-verified 2026-11-28, spike runs 4/5):

1. The .app lands at <install_root>/<name>/<DisplayName>.app where
   install_root = ~/gamemakerstudio2/GM_MAC (option_mac_output_dir +
   GM_MAC) and DisplayName = option_mac_display_name. The install dir
   carries junk (${project_name}.app from failed run4, YoYo Runner.app
   runner staging) so resolution is display-name exact, never a scan.
2. Igor strips signing (blank signing identity); `open` fails with
   NSCocoaErrorDomain 256 until the bundle is ad-hoc re-signed:
       codesign --force --deep --sign - <app>
   verified with: codesign --verify --deep --strict <app>
"""

import json
import os
import re
import shutil
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

INSTALL_ROOT = os.path.expanduser("~/gamemakerstudio2/GM_MAC")


class PackagingError(Exception):
    """Loud packaging failure — missing artifact, broken signing, etc."""


def parse_lenient(path):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def resolve_display_name(project_dir):
    """option_mac_display_name from <project_dir>/options/mac/options_mac.yy.
    Raises loudly when absent — never guess."""
    opts = os.path.join(str(project_dir), "options", "mac", "options_mac.yy")
    if not os.path.isfile(opts):
        raise PackagingError("macOS options file missing: %s" % opts)
    try:
        data = parse_lenient(opts)
    except Exception as exc:
        raise PackagingError("cannot parse %s: %r" % (opts, exc))
    name = data.get("option_mac_display_name")
    if not name:
        raise PackagingError("option_mac_display_name absent in %s" % opts)
    return name


def find_app(install_dir, display_name):
    """<install_dir>/<display_name>.app — exact, junk ignored. Loud when missing."""
    app = os.path.join(str(install_dir), display_name + ".app")
    if not os.path.isdir(app):
        raise PackagingError("expected .app missing: %s" % app)
    return app


def _run_codesign(args):
    proc = subprocess.run(["codesign"] + args, capture_output=True, text=True)
    return proc


def verify_app(app_path):
    """codesign --verify --deep --strict — True when the bundle passes."""
    return _run_codesign(["--verify", "--deep", "--strict", str(app_path)]).returncode == 0


def sign_app(app_path):
    """Ad-hoc re-sign the bundle: codesign --force --deep --sign - <app>,
    then verify --deep --strict. Returns the app path. Raises PackagingError
    with the codesign output on any failure."""
    app_path = str(app_path)
    if not os.path.isdir(app_path):
        raise PackagingError("cannot sign — not a directory bundle: %s" % app_path)
    proc = _run_codesign(["--force", "--deep", "--sign", "-", app_path])
    if proc.returncode != 0:
        raise PackagingError(
            "codesign --force --deep --sign - failed rc=%d on %s\n%s%s"
            % (proc.returncode, app_path, proc.stdout, proc.stderr))
    verify = _run_codesign(["--verify", "--deep", "--strict", app_path])
    if verify.returncode != 0:
        raise PackagingError(
            "codesign --verify --deep --strict failed rc=%d on %s after signing\n%s%s"
            % (verify.returncode, app_path, verify.stdout, verify.stderr))
    return app_path


def collect_and_sign(name="void_stranger", project_dir=None, install_root=None,
                     display_name=None, dest_dir=None):
    """Locate the Igor-built .app, ad-hoc re-sign it, return its path.

    project_dir: used to resolve the display name from the generated
        project options (default <repo>/yyp). display_name overrides.
    install_root: default ~/gamemakerstudio2/GM_MAC.
    dest_dir: when given, the signed bundle is copied there and the copy's
        path returned; otherwise the in-place path."""
    project_dir = project_dir or os.path.join(REPO, "yyp")
    install_root = install_root or INSTALL_ROOT
    display_name = display_name or resolve_display_name(project_dir)
    install_dir = os.path.join(install_root, name)
    app = find_app(install_dir, display_name)
    signed = sign_app(app)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, os.path.basename(signed))
        if os.path.exists(dest):
            shutil.rmtree(dest)
        shutil.copytree(signed, dest, symlinks=True)
        # copy preserves the signature; verify the copy before returning it
        if not verify_app(dest):
            # copied bundles occasionally need a re-touch (quarantine/xattr)
            sign_app(dest)
        return dest
    return signed




# ----------------------------------------------------------------------
# per-platform collection
# ----------------------------------------------------------------------

def collect_generic(name="void_stranger", project_dir=None, install_root=None,
                    platform="windows"):
    """Collect-only packaging for platforms without a signing step.

    Windows: the artifact is a zip (PackageZip verb) or an unpacked exe dir —
    no codesign equivalent exists; signtool is optional and out of scope.
    PROBE-REQUIRED (phase 5): exact install_root layout on Windows
    (option_windows has no output_dir key — Igor's install layout there is
    manual-undocumented; hypothesis: <build target dir>, resolve from the
    compile report's install_dir instead of a hardcoded root).
    Linux: remote-target shaped — collection happens on the SSH target;
    this function is a stub raising loudly until the phase-5 probe.
    """
    if platform == "linux":
        raise PackagingError(
            "Linux collection is remote-target shaped (device contract "
            "unknown) — phase-5 probe required")
    raise PackagingError(
        "windows collect not yet probe-verified — resolve artifact from the "
        "compile report install_dir in the phase-5 host session")


def main(argv):
    import sys
    name = argv[1] if len(argv) > 1 else "void_stranger"
    try:
        path = collect_and_sign(name=name)
    except PackagingError as exc:
        print("FAIL - %s" % exc)
        return 1
    print("signed app: %s" % path)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv))
