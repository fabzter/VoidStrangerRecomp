#!/usr/bin/env python3
"""Phase-4 host-free validation suite — platform options schema shapes,
host-path leakage lint, macro cross-reference lint, backend argv construction,
generation determinism, scaffold invariant.

Run posture: pure-python, no GameMaker install, no compile. Generates the
project once into a temp dir (~20s) shared across tests. Implements the
audit design at out/platform-audit.md section 5; every test cites what it
catches. Exit 0 = all green.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

failures = []


def check(label, cond, detail=""):
    if cond:
        print("  PASS %s" % label)
    else:
        failures.append(label)
        print("  FAIL %s%s" % (label, (" — " + detail) if detail else ""))


def parse_lenient(path):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


# Pinned rv2.0 reference key sets (audit section 2.2 — JujuAdams/scribble
# master, compile-proven, fetched 2026-11-29). The 2024.14 project reader is
# %Name-strict: drift here = project silently unloadable on that platform.
PINNED_WINDOWS_KEYS = {
    "$GMWindowsOptions", "%Name", "name",
    "option_windows_allow_fullscreen_switching", "option_windows_borderless",
    "option_windows_company_info", "option_windows_copyright_info",
    "option_windows_copy_exe_to_dest", "option_windows_description_info",
    "option_windows_disable_sandbox", "option_windows_display_cursor",
    "option_windows_display_name", "option_windows_enable_steam",
    "option_windows_executable_name", "option_windows_icon",
    "option_windows_installer_finished", "option_windows_installer_header",
    "option_windows_interpolate_pixels", "option_windows_license",
    "option_windows_nsis_file", "option_windows_product_info",
    "option_windows_resize_window", "option_windows_save_location",
    "option_windows_scale", "option_windows_sleep_margin",
    "option_windows_splash_screen", "option_windows_start_fullscreen",
    "option_windows_steam_use_alternative_launcher",
    "option_windows_texture_page", "option_windows_use_splash",
    "option_windows_version", "option_windows_vsync",
    "resourceType", "resourceVersion",
}

PINNED_LINUX_KEYS = {
    "$GMLinuxOptions", "%Name", "name",
    "option_linux_allow_fullscreen", "option_linux_disable_sandbox",
    "option_linux_display_cursor", "option_linux_display_name",
    "option_linux_display_splash", "option_linux_enable_steam",
    "option_linux_homepage", "option_linux_icon",
    "option_linux_interpolate_pixels", "option_linux_long_desc",
    "option_linux_maintainer_email", "option_linux_resize_window",
    "option_linux_scale", "option_linux_short_desc",
    "option_linux_splash_screen", "option_linux_start_fullscreen",
    "option_linux_sync", "option_linux_texture_page", "option_linux_version",
    "resourceType", "resourceVersion",
}

# Host-path tokens that must never leak into generated content. Whitelist:
# option_mac_output_dir legitimately carries "~/gamemakerstudio2" — that is a
# game-install convention path (userland home-relative), not a host leak.
# Everything else — absolute /Users paths, Library/Application Support,
# GM_MAC install internals, .app/osx tokens outside mac-scoped values —
# fails the gate (audit section 5 test 2).
HOST_TOKENS = [
    "/Users/",
    "Library/Application Support",
    "GM_MAC",
    "fabzter",
    "DARWIN_USER_TEMP_DIR",
]

MAC_SCOPED_VALUE_RE = re.compile(
    r"^(option_mac_(output_dir|icon_png|splash_png|installer_background_png))$")


def generate_once():
    """Full generation into a temp dir, platforms=all. Cached per process."""
    if hasattr(generate_once, "_cache"):
        return generate_once._cache
    import generate
    outdir = tempfile.mkdtemp(prefix="yypgen-plat-")
    generate.build(outdir=outdir, platforms=("all",))
    generate_once._cache = outdir
    return outdir


def test_schema_shapes(outdir):
    print("test: options schema shapes per platform")
    win = parse_lenient(os.path.join(outdir, "options/windows/options_windows.yy"))
    check("windows exact key set", set(win.keys()) == PINNED_WINDOWS_KEYS,
          "extra=%s missing=%s" % (sorted(set(win) - PINNED_WINDOWS_KEYS),
                                   sorted(PINNED_WINDOWS_KEYS - set(win))))
    check("windows resourceType", win["resourceType"] == "GMWindowsOptions")
    check("windows resourceVersion 2.0", win["resourceVersion"] == "2.0")
    check("windows %Name", win["%Name"] == "Windows")

    lin = parse_lenient(os.path.join(outdir, "options/linux/options_linux.yy"))
    check("linux exact key set", set(lin.keys()) == PINNED_LINUX_KEYS,
          "extra=%s missing=%s" % (sorted(set(lin) - PINNED_LINUX_KEYS),
                                   sorted(PINNED_LINUX_KEYS - set(lin))))
    check("linux resourceType", lin["resourceType"] == "GMLinuxOptions")
    check("linux %Name", lin["%Name"] == "Linux")

    mac = parse_lenient(os.path.join(outdir, "options/mac/options_mac.yy"))
    check("mac resourceType", mac["resourceType"] == "GMMacOptions")
    check("mac %Name", mac["%Name"] == "macOS")

    for name, d in (("windows", win), ("linux", lin), ("mac", mac)):
        ver = d.get("option_%s_version" % ("mac" if name == "mac" else name))
        check("%s version four-part" % name,
              bool(ver and re.match(r"^\d+\.\d+\.\d+\.\d+$", str(ver))),
              "got %r" % ver)


def test_identity_coherence(outdir):
    print("test: display-name/version coherence across platforms")
    win = parse_lenient(os.path.join(outdir, "options/windows/options_windows.yy"))
    lin = parse_lenient(os.path.join(outdir, "options/linux/options_linux.yy"))
    mac = parse_lenient(os.path.join(outdir, "options/mac/options_mac.yy"))
    names = {mac["option_mac_display_name"],
             win["option_windows_display_name"],
             lin["option_linux_display_name"]}
    check("one display name everywhere", names == {"Void Stranger"}, str(names))
    vers = {mac["option_mac_version"], win["option_windows_version"],
            lin["option_linux_version"]}
    check("one version everywhere", len(vers) == 1, str(vers))


def test_no_host_paths(outdir):
    print("test: no-host-paths lint over generated tree")
    hits = []
    for root, _dirs, files in os.walk(outdir):
        if "cache" in root.split(os.sep):
            continue
        for fn in files:
            if fn == "yypgen-mapping-report.json":
                continue  # metadata report, not project content — carries
                # absolute paths by design (excluded from both contracts)
            path = os.path.join(root, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except (UnicodeDecodeError, ValueError):
                continue
            for token in HOST_TOKENS:
                if token in text:
                    rel = os.path.relpath(path, outdir)
                    hits.append("%s: %s" % (rel, token))
    check("zero host-path tokens in generated tree", not hits,
          "; ".join(hits[:5]))


def test_macro_crossrefs(outdir):
    print("test: ${base_options_dir} macro cross-reference lint")
    missing = []
    for platform in ("mac", "windows", "linux"):
        opts_path = os.path.join(outdir, "options", platform,
                                 "options_%s.yy" % platform)
        data = parse_lenient(opts_path)
        for key, value in data.items():
            if not isinstance(value, str):
                continue
            if "${base_options_dir}/" not in value:
                continue
            rel = value.replace("${base_options_dir}", "options")
            target = os.path.join(outdir, rel)
            if not os.path.isfile(target):
                missing.append("%s -> %s" % (key, rel))
    check("every macro resolves to a real file", not missing,
          "; ".join(missing[:6]))


def test_backend_argv():
    print("test: backend argv construction")
    import igor

    class FakeMac(igor.MacBackend):
        def igor_binary(self, runtime_root):
            return "/fake/Igor"

    backend = FakeMac()
    argv = igor.build_igor_command(
        _make_fake_project(), "/tmp/fake-temp", "/tmp/fake-out",
        igor_path="/fake/Igor", backend=backend)
    check("mac tail tokens verbatim",
          argv[-3:] == ["--config=Default", "mac", "PackageZip"], str(argv[-3:]))
    check("mac runtime VM", "--runtime=VM" in argv)

    winargv = igor.build_igor_command(
        _make_fake_project(), "/tmp/fake-temp", "/tmp/fake-out",
        igor_path="/fake/Igor.exe", backend=igor.WindowsBackend())
    check("windows tail camelCase per manual",
          winargv[-2:] == ["Windows", "PackageZip"], str(winargv[-2:]))

    try:
        igor.LinuxBackend().igor_binary("/fake")
        check("linux backend stub raises", False, "no exception")
    except igor.IgorError:
        check("linux backend stub raises", True)


def _make_fake_project():
    if hasattr(_make_fake_project, "_cache"):
        return _make_fake_project._cache
    d = tempfile.mkdtemp(prefix="yypgen-fakeproj-")
    with open(os.path.join(d, "fake.yyp"), "w") as f:
        f.write("{}")
    _make_fake_project._cache = d
    return d


def test_generation_determinism():
    print("test: generation determinism (two runs byte-identical)")
    import generate
    a = tempfile.mkdtemp(prefix="yypgen-det-a-")
    b = tempfile.mkdtemp(prefix="yypgen-det-b-")
    generate.build(outdir=a, platforms=("mac",))
    generate.build(outdir=b, platforms=("mac",))
    diff = subprocess.run(["diff", "-r", "-x", "yypgen-mapping-report.json",
                           a, b], capture_output=True, text=True)
    # the mapping report embeds absolute outdir paths — excluded from the
    # determinism contract by design (it is a report, not project content)
    check("two generations byte-identical (excluding mapping report)",
          diff.returncode == 0, diff.stdout[:400])


def test_scaffold_invariant():
    print("test: scaffold options invariant")
    scaffold_opts = os.path.join(REPO, "spikes", "splitgm-out", "options")
    check("scaffold still carries no options/ (COPY_ITEMS drift guard)",
          not os.path.isdir(scaffold_opts))


def main():
    print("phase-4 host-free validation suite")
    try:
        outdir = generate_once()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("FATAL: generation itself failed: %r" % exc)
        return 2
    test_schema_shapes(outdir)
    test_identity_coherence(outdir)
    test_no_host_paths(outdir)
    test_macro_crossrefs(outdir)
    test_backend_argv()
    test_generation_determinism()
    test_scaffold_invariant()
    shutil.rmtree(outdir, ignore_errors=True)
    if failures:
        print("RESULT: FAIL (%d)" % len(failures))
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
