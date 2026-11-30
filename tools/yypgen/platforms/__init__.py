"""Platform registry for yypgen generation.

Maps platform name -> options emitter module. Compile backends live in
igor_backends (WS-B); generation cares only about options emission.
Multiple platforms' options coexist in one project by directory convention
(see audit out/platform-audit.md section 2.3).
"""

import importlib

EMITTERS = {
    "mac": "platforms.options_mac",
    "windows": "platforms.options_windows",
    "linux": "platforms.options_linux",
}

VALID_PLATFORMS = tuple(EMITTERS)


def emit_options(project_root, platforms):
    """Emit options/<platform>/options_<platform>.yy for each named platform.

    platforms: iterable of names from VALID_PLATFORMS. Returns list of paths.
    """
    written = []
    for name in platforms:
        if name not in EMITTERS:
            raise ValueError(f"unknown platform {name!r}; valid: {VALID_PLATFORMS}")
        mod = importlib.import_module(EMITTERS[name])
        written.append(mod.write_options(project_root))
    return written
