#!/usr/bin/env python3
"""Windows options emitter for the yyp generator.

Writes options/windows/options_windows.yy — a GMWindowsOptions rv2.0 resource
discovered by directory convention. Key set and order pinned from the
compile-proven reference (JujuAdams/scribble master, fetched 2026-11-29) —
the 2024.14 project reader is %Name-strict and rv1.x shapes are rejected
(audit out/platform-audit.md section 2.2).

Values map the original game where known: display name and version match the
donor (ver 1.1.3, readme_vs.txt), company is the developer System Erasure.
enable_steam False matches the pipeline's steamworks-stub strategy.
"""

import json
import os

WINDOWS_OPTIONS = {
    "$GMWindowsOptions": "",
    "%Name": "Windows",
    "name": "Windows",
    "option_windows_allow_fullscreen_switching": False,
    "option_windows_borderless": False,
    "option_windows_company_info": "System Erasure",
    "option_windows_copyright_info": "System Erasure",
    "option_windows_copy_exe_to_dest": False,
    "option_windows_description_info": "Void Stranger",
    "option_windows_disable_sandbox": False,
    "option_windows_display_cursor": True,
    "option_windows_display_name": "Void Stranger",
    "option_windows_enable_steam": False,
    "option_windows_executable_name": "${project_name}",
    "option_windows_icon": "${base_options_dir}/windows/icons/icon.ico",
    "option_windows_installer_finished":
        "${base_options_dir}/windows/installer/finished.bmp",
    "option_windows_installer_header":
        "${base_options_dir}/windows/installer/header.bmp",
    "option_windows_interpolate_pixels": False,
    "option_windows_license":
        "${base_options_dir}/windows/installer/license.txt",
    "option_windows_nsis_file":
        "${base_options_dir}/windows/installer/nsis_script.nsi",
    "option_windows_product_info": "Void Stranger",
    "option_windows_resize_window": False,
    "option_windows_save_location": 0,
    "option_windows_scale": 0,
    "option_windows_sleep_margin": 10,
    "option_windows_splash_screen":
        "${base_options_dir}/windows/splash/splash.png",
    "option_windows_start_fullscreen": False,
    "option_windows_steam_use_alternative_launcher": False,
    "option_windows_texture_page": "2048x2048",
    "option_windows_use_splash": False,
    "option_windows_version": "1.1.3.0",
    "option_windows_vsync": False,
    "resourceType": "GMWindowsOptions",
    "resourceVersion": "2.0",
}


def write_options(project_root):
    """Write options/windows/options_windows.yy under project_root."""
    outdir = os.path.join(project_root, "options", "windows")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "options_windows.yy")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(WINDOWS_OPTIONS, f, indent=2)
        f.write("\n")
    return path
