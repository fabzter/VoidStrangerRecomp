#!/usr/bin/env python3
"""Linux options emitter for the yyp generator.

Writes options/linux/options_linux.yy — a GMLinuxOptions rv2.0 resource
discovered by directory convention. Key set and order pinned from the
compile-proven reference (JujuAdams/scribble master, fetched 2026-11-29;
audit out/platform-audit.md section 2.2).

Note the Linux TARGET is remote-shaped in GameMaker (Igor -- Linux Package
requires /device=) — options emission is host-free but compilation needs the
phase-5 probe session on real infrastructure.
"""

import json
import os

LINUX_OPTIONS = {
    "$GMLinuxOptions": "",
    "%Name": "Linux",
    "name": "Linux",
    "option_linux_allow_fullscreen": False,
    "option_linux_disable_sandbox": False,
    "option_linux_display_cursor": True,
    "option_linux_display_name": "Void Stranger",
    "option_linux_display_splash": False,
    "option_linux_enable_steam": False,
    "option_linux_homepage": "",
    "option_linux_icon": "${base_options_dir}/linux/icons/64.png",
    "option_linux_interpolate_pixels": False,
    "option_linux_long_desc": "",
    "option_linux_maintainer_email": "",
    "option_linux_resize_window": False,
    "option_linux_scale": 0,
    "option_linux_short_desc": "",
    "option_linux_splash_screen":
        "${base_options_dir}/linux/splash/splash.png",
    "option_linux_start_fullscreen": False,
    "option_linux_sync": False,
    "option_linux_texture_page": "2048x2048",
    "option_linux_version": "1.1.3.0",
    "resourceType": "GMLinuxOptions",
    "resourceVersion": "2.0",
}


def write_options(project_root):
    """Write options/linux/options_linux.yy under project_root."""
    outdir = os.path.join(project_root, "options", "linux")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "options_linux.yy")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(LINUX_OPTIONS, f, indent=2)
        f.write("\n")
    return path
