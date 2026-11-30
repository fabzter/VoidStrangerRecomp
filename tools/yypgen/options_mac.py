"""Compatibility shim — the emitter moved to platforms/options_mac.py.

Kept so existing callers (`import options_mac; write_mac_options(...)`) keep
working; new code should go through the platforms registry.
"""

from platforms.options_mac import MAC_OPTIONS, write_options


def write_mac_options(project_root):
    return write_options(project_root)
