#!/usr/bin/env python3
"""yypgen steamworks stub — task 6.

Consumes:
  tree/gml/*.gml                      the ground-truth census: every bare
                                      steam_-prefixed token (regex \\bsteam_\\w+
                                      — scr_steam_* script asset names are
                                      word-interior and never match)
  tree/extensions/steamworks.json     the original Steamworks_x64.dll
                                      extension metadata (233 functions) —
                                      argument counts for the stub declarations

Produces:
  <outdir>/extensions/SteamworksStub/SteamworksStub.yy   GMExtension rv2.0
  <outdir>/extensions/SteamworksStub/SteamworksStub.gml  legacy-#define GML
                                                         no-op implementations
  registrations in void_stranger.yyp resources + resource_order + the
  Extensions GMFolder.

Why a stub exists at all: the original game binds steam_* calls against the
native Steamworks_x64.dll extension. The macOS VM recomp cannot ship the
Windows dll (and must not ship real steamworks anyway — this is a
recompilation, not a steam build). Unbound calls crash at RUNTIME, not
compile time (boot evidence: obj_game_Create_0 crashes on
steam_utils_is_steam_running_on_steam_deck). The stub binds every referenced
symbol to a no-op GML function returning deterministic FAILURE semantics —
steam present-but-inactive, never steam present-and-broken:
  steam_initialised()                      -> false
  steam_stats_ready()                      -> false
  steam_utils_is_steam_running_on_steam_deck() -> false
  steam_is_screenshot_requested()          -> false
  steam_get_achievement(name)              -> false  (never unlocked)
  steam_set_achievement(name)              -> no-op void (achievements inert)
  steam_clear_achievement(name)            -> no-op void
  steam_update()                           -> no-op void
  steam_send_screenshot(file,w,h)          -> no-op void
  steam_shutdown()                         -> no-op void
scr_steam_achievement's guards (steam_initialised() && steam_stats_ready())
therefore evaluate false and the achievement bodies never execute — the exact
semantics of a non-steam build, which is what the boot path needs.

GML file convention: legacy `#define <name>` blocks — the compile-proven
modern extension-gml shape (NOGX, Pixel-Composer libfilesystem, ZipWriter all
ship it in 2024-era projects; the IDE's own extension editor emits it). The
`function` keyword at file scope is a SCRIPT-asset feature, not extension-gml.

.yy shape evidence: GMExtension rv2.0 modern shape mirrored from real-project
references (Pixel-Composer libsysinfo/patreon_key, YoYoGames GMEXT-Firebase —
gh api code search 2026-11-28): $GMExtension/%Name, GMExtensionFile entries
with kind 2 (gml), GMExtensionFunction entries with kind 2 + returnType 2
(real) — the uniform stub contract. copyToTargets -1 (all targets): the
no-op GML compiles on every platform. init unset: no initialization needed —
the original initScript steam_init is itself an unreferenced dll artifact.
"""

import json
import os
import re

import regutil

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")

# deterministic-return contract per census symbol family: boolean query
# functions return false; action/void functions are explicit no-op `return`.
# any census token not listed defaults to `return false` (the safe inactive
# semantics for unknown queries) — but every token MUST be reviewed: the
# census for this game is closed-world (10 symbols, controller-pinned).
VOID_NOOP = {
    "steam_update",
    "steam_send_screenshot",
    "steam_shutdown",
    "steam_set_achievement",
    "steam_clear_achievement",
}

ARG_NAMES = ["arg0", "arg1", "arg2", "arg3", "arg4", "arg5", "arg6", "arg7"]


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def census_tokens(tree_dir):
    """every bare steam_-prefixed token in tree GML — the completeness ground
    truth. Scr_steam_* script asset names never match: `steam` is
    word-interior there (preceded by `_`, a word character), so \\b excludes
    them by construction."""
    tokens = set()
    gml_dir = os.path.join(tree_dir, "gml")
    for fn in os.listdir(gml_dir):
        if not fn.endswith(".gml"):
            continue
        src = open(os.path.join(gml_dir, fn), encoding="utf-8").read()
        tokens.update(re.findall(r"\bsteam_\w+", src))
    return sorted(tokens)


def original_argcounts(tree_dir, tokens):
    """argumentCount per token from the original Steamworks_x64.dll extension
    metadata; tokens absent from the metadata are loud (reported by caller)."""
    meta_path = os.path.join(tree_dir, "extensions", "steamworks.json")
    meta = json.load(open(meta_path, encoding="utf-8"))
    counts = {}
    for fobj in meta["files"]:
        for fn in fobj.get("functions", []):
            counts[fn["name"]] = fn["argumentCount"]
    result = {}
    missing = []
    for tok in tokens:
        if tok in counts:
            result[tok] = counts[tok]
        else:
            missing.append(tok)
    return result, missing


def build_gml(tokens, argcounts):
    """the SteamworksStub.gml source — legacy #define blocks, one per census
    token, deterministic failure semantics, argument[N] arity evidence
    matching the original dll metadata."""
    lines = [
        "// SteamworksStub — recomp no-op replacement for the original",
        "// Steamworks_x64.dll native extension (Windows-only, unshippable).",
        "// Every steam_* symbol referenced anywhere in the game's GML is",
        "// bound here to a no-op returning deterministic failure semantics:",
        "// steam is present-but-INACTIVE, never present-and-broken.",
        "// Generated by tools/yypgen/steamstub.py — do not hand-edit;",
        "// regenerate with generate.build().",
        "",
    ]
    for tok in tokens:
        argc = argcounts.get(tok, 0)
        lines.append("#define " + tok)
        if argc:
            # touch every declared argument — arity evidence AND defense
            # against callers passing values the no-op must accept silently
            touch = ", ".join("argument[%d]" % i for i in range(argc))
            lines.append("var _args = [%s];" % touch)
        if tok in VOID_NOOP:
            lines.append("// no-op void — action semantics in the original dll")
            lines.append("return;")
        else:
            lines.append("// query semantics — deterministic failure: steam inactive")
            lines.append("return false;")
        lines.append("")
    return "\n".join(lines)


def build_extension_file_entry(argcounts):
    """the single GMExtensionFile entry for SteamworksStub.gml — kind 2 (gml)
    with every census token declared as a GMExtensionFunction."""
    functions = []
    for tok in sorted(argcounts):
        functions.append({
            "$GMExtensionFunction": "",
            "%Name": tok,
            "argCount": argcounts[tok],
            "args": [],
            "documentation": "",
            "externalName": tok,
            "help": "%s — recomp no-op stub (steam inactive)" % tok,
            "hidden": False,
            "kind": 2,
            "name": tok,
            "resourceType": "GMExtensionFunction",
            "resourceVersion": "2.0",
            "returnType": 2,
        })
    return {
        "$GMExtensionFile": "v1",
        "%Name": "SteamworksStub.gml",
        "constants": [],
        "copyToTargets": -1,
        "filename": "SteamworksStub.gml",
        "final": "",
        "functions": functions,
        "init": "",
        "kind": 2,
        "name": "SteamworksStub.gml",
        "origname": "",
        "ProxyFiles": [],
        "resourceType": "GMExtensionFile",
        "resourceVersion": "2.0",
        "uncompress": False,
        "usesRunnerInterface": False,
    }


def build_extension_yy(argcounts):
    """GMExtension rv2.0 — the full modern key set mirrored from the
    real-project references (Pixel-Composer/YoYoGames GMEXT), with every
    platform-injection key empty/false."""
    return {
        "$GMExtension": "",
        "%Name": "SteamworksStub",
        "androidactivityinject": "",
        "androidclassname": "",
        "androidcodeinjection": "",
        "androidinject": "",
        "androidmanifestinject": "",
        "androidPermissions": [],
        "androidProps": False,
        "androidsourcedir": "",
        "author": "",
        "classname": "",
        "ConfigValues": {},
        "copyToTargets": -1,
        "description": "Recomp no-op stub for the original Steamworks extension",
        "exportToGame": True,
        "extensionVersion": "1.0.0",
        "files": [build_extension_file_entry(argcounts)],
        "gradleinject": "",
        "hasConvertedCodeInjection": True,
        "helpfile": "",
        "HTML5CodeInjection": "",
        "html5Props": False,
        "IncludedResources": [],
        "installdir": "",
        "iosCocoaPodDependencies": "",
        "iosCocoaPods": "",
        "ioscodeinjection": "",
        "iosdelegatename": "",
        "iosplistinject": "",
        "iosProps": False,
        "iosSystemFrameworkEntries": [],
        "iosThirdPartyFrameworkEntries": [],
        "license": "",
        "maccompilerflags": "",
        "maclinkerflags": "",
        "macsourcedir": "",
        "name": "SteamworksStub",
        "options": [],
        "optionsFile": "options.json",
        "packageId": "",
        "parent": {"name": "Extensions", "path": "folders/Extensions.yy"},
        "productId": "",
        "resourceType": "GMExtension",
        "resourceVersion": "2.0",
        "sourcedir": "",
        "supportedTargets": -1,
        "tvosclassname": None,
        "tvosCocoaPodDependencies": "",
        "tvosCocoaPods": "",
        "tvoscodeinjection": "",
        "tvosdelegatename": None,
        "tvosmaccompilerflags": "",
        "tvosmaclinkerflags": "",
        "tvosplistinject": "",
        "tvosProps": False,
        "tvosSystemFrameworkEntries": [],
        "tvosThirdPartyFrameworkEntries": [],
    }


def inject(project_dir, report, tree_dir=None):
    """Emit the SteamworksStub extension covering the live tree census.
    Mutates project_dir in place; appends stats + loud unmapped entries."""
    tree_dir = tree_dir or TREE
    tokens = census_tokens(tree_dir)
    argcounts, missing_meta = original_argcounts(tree_dir, tokens)
    for tok in missing_meta:
        # census token absent from the original extension metadata — loud,
        # stubbed with 0 args rather than silently skipped: the completeness
        # invariant is 'every token has a stub', and an unknown token is a
        # finding the report must surface.
        report["unmapped"].append(
            {"kind": "steam-census", "file": tok,
             "why": "token absent from original steamworks extension metadata — "
                    "stubbed with 0 args"})
        argcounts.setdefault(tok, 0)

    ext_dir = os.path.join(project_dir, "extensions", "SteamworksStub")
    os.makedirs(ext_dir, exist_ok=True)
    with open(os.path.join(ext_dir, "SteamworksStub.gml"), "w", encoding="utf-8") as f:
        f.write(build_gml(tokens, argcounts))
    _write_json(os.path.join(ext_dir, "SteamworksStub.yy"),
                build_extension_yy(argcounts))

    report["steam_stubs"] = len(tokens)
    report["steam_stub_tokens"] = tokens

    yyp_path = os.path.join(project_dir, "void_stranger.yyp")
    ro_path = os.path.join(project_dir, "void_stranger.resource_order")
    regutil.register_folder(yyp_path, ro_path, project_dir, "Extensions", report)
    entries = [("SteamworksStub", "extensions/SteamworksStub/SteamworksStub.yy")]
    if regutil.insert_yyp_resources(yyp_path, entries, report) and \
            regutil.append_resource_order(ro_path, entries, report):
        report["steam_registered"] = True
