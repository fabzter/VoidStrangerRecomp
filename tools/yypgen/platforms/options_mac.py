#!/usr/bin/env python3
"""macOS options emitter for the yyp generator.

Writes options/mac/options_mac.yy — a GMMacOptions resource discovered by the
compiler via directory convention (NOT registered in the .yyp). The values are
the spike-proven set (compile attempts 3-5, 2026-11-28): blank signing identity
(Igor strips the stale signature; the packaging pipeline ad-hoc re-signs),
literal display name (the ${project_name} macro never expands headless),
arm64+x86_64 universal, version 1.1.3.0 matching the original game.

The options/ directory is created on demand. Emission is registry-driven
via platforms/__init__.py; sibling platforms have their own emitters.
"""

import json
import os

# Key order mirrors the spike-proven reference file verbatim; json.dumps
# preserves insertion order so the emitted file is byte-near-identical to it.
MAC_OPTIONS = {
    "$GMMacOptions": "",
    "%Name": "macOS",
    "name": "macOS",
    "option_mac_allow_fullscreen": False,
    "option_mac_allow_incoming_network": False,
    "option_mac_allow_outgoing_network": False,
    "option_mac_apple_sign_in": False,
    "option_mac_app_category": "Games",
    "option_mac_app_id": "com.voidstranger.recomp",
    "option_mac_arm64": True,
    "option_mac_build_app_store": False,
    "option_mac_build_number": 0,
    "option_mac_copyright": "",
    "option_mac_disable_sandbox": False,
    "option_mac_display_cursor": True,
    "option_mac_display_name": "Void Stranger",
    "option_mac_enable_retina": False,
    "option_mac_enable_steam": False,
    "option_mac_icon_png": "${base_options_dir}/mac/icons/1024.png",
    "option_mac_installer_background_png":
        "${base_options_dir}/mac/splash/installer_background.png",
    "option_mac_interpolate_pixels": False,
    "option_mac_menu_dock": False,
    "option_mac_min_version": "10.10",
    "option_mac_output_dir": "~/gamemakerstudio2",
    "option_mac_resize_window": False,
    "option_mac_scale": 0,
    "option_mac_signing_identity": "",
    "option_mac_splash_png": "${base_options_dir}/mac/splash/splash.png",
    "option_mac_start_fullscreen": False,
    "option_mac_team_id": "",
    "option_mac_texture_page": "2048x2048",
    "option_mac_version": "1.1.3.0",
    "option_mac_vsync": False,
    "option_mac_x86_64": True,
    "resourceType": "GMMacOptions",
    "resourceVersion": "2.0",
}


def write_options(project_root):
    """Write options/mac/options_mac.yy under project_root. Returns the path."""
    outdir = os.path.join(project_root, "options", "mac")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "options_mac.yy")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(MAC_OPTIONS, f, indent=2)
        f.write("\n")
    return path
