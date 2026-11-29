#!/usr/bin/env python3
"""Task 7-enum enum registration consistency test — the enumlab-proven rule.

The enumlab controlled experiment (out/igor-t7enum/EXPERIMENT-RESULTS.md,
runtime 2024.14.2.255) proved in a minimal project:

  - an enum-declaring script resolves in object bytecode ONLY when the script
    asset is registered in the .yyp resources[] list AND its internal .yy
    name == the .yy/.gml file basename == the registered name;
  - the internal-name/basename mismatch ALONE makes the asset compiler
    silently drop the script entirely (Scripts table empty in the compiled
    artifact, zero errors, zero warnings);
  - missing resources[] registration ALONE is equally fatal — resource_order
    registration does NOT compensate;
  - unresolved enums compile SILENTLY to `push.v builtin.<enumname>` +
    member-read bytecode (the obj_menu menutype failure mode).

This test pins the generation contract against both defects:
  (a) enum_decls .yy internal name == .yy/.gml file basename == directory
      basename (fully consistent, per the experiment-proven requirement);
  (b) the .yyp resources[] entry for enum_decls carries the same name and a
      path whose basename matches it, exactly once;
  (c) the resource_order entry matches too;
  (d) CENSUS: every script asset in the generated project satisfies the
      consistency invariant — internal .yy name == file basename == yyp
      registered name == resource_order name, registered exactly once in
      each, and every scripts/ directory on disk is registered (no unlisted
      script dirs — the silent-drop failure mode);
  (e) inverse: no resources[] entry points at a script path that does not
      exist on disk.

Plain-python asserts run as a script (test_enrichment.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_enumreg.py
"""

import json
import os
import re
import sys
import shutil
import atexit
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))

SCAFFOLD = os.path.join(REPO, "spikes", "splitgm-out")
# final-fixwave M3: scratch outdir — the suite must NEVER regenerate the
# shared repo yyp/ directory in place (a concurrent compile reading yyp/ mid-
# regeneration would consume corrupted input; the rule was documented but
# unenforced). generate.build(outdir=...) is parameterized for exactly this.
# Set YYPGEN_TEST_KEEP=1 to keep the scratch tree for debugging.
YYP = tempfile.mkdtemp(prefix="yypgen-enumreg-test-")

def _cleanup_scratch_yyp():
    if os.environ.get("YYPGEN_TEST_KEEP"):
        print("scratch yyp outdir kept: " + YYP)
        return
    shutil.rmtree(YYP, ignore_errors=True)

atexit.register(_cleanup_scratch_yyp)


def parse_lenient(path):
    s = open(path, encoding="utf-8").read()
    s = re.sub(r",(\s*[}\]])", r"\1", s)
    return json.loads(s)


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
        import generate
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/generate.py: %s" % exc)
        return 1

    # build the project fresh — the test must see generation output, not
    # whatever stale state yyp/ happens to hold.
    try:
        report = generate.build(outdir=YYP)
    except Exception as exc:
        print("FAIL - generate.build() raised: %r" % exc)
        return 1
    check(report.get("enum_decls_registered") is True,
          "build report marks enum_decls registered")

    yyp_path = os.path.join(YYP, "void_stranger.yyp")
    ro_path = os.path.join(YYP, "void_stranger.resource_order")
    yyp = parse_lenient(yyp_path)
    ro = parse_lenient(ro_path)

    # ------------------------------------------------------------------
    # (a-c) enum_decls — the exact consistency the experiment proved fatal.
    # ------------------------------------------------------------------
    scripts_root = os.path.join(YYP, "scripts")
    enum_dirs = [d for d in os.listdir(scripts_root) if d.startswith("enum_decls")]
    check(len(enum_dirs) == 1,
          "(a) exactly one enum_decls* script directory (got %s)" % enum_dirs)
    if enum_dirs:
        d = enum_dirs[0]
        base_expected = d  # basename == directory name, scaffold convention
        yy_file = os.path.join(scripts_root, d, d + ".yy")
        gml_file = os.path.join(scripts_root, d, d + ".gml")
        check(os.path.isfile(yy_file),
              "(a) %s/%s.yy present" % (d, d))
        check(os.path.isfile(gml_file),
              "(a) %s/%s.gml present" % (d, d))
        if os.path.isfile(yy_file):
            yy = parse_lenient(yy_file)
            check(yy.get("name") == base_expected,
                  "(a) internal .yy name == basename %r (got %r) — mismatch "
                  "silently drops the script asset, enumlab-proven"
                  % (base_expected, yy.get("name")))
            check(yy.get("%Name") == base_expected,
                  "(a) .yy %%Name == basename %r (got %r)"
                  % (base_expected, yy.get("%Name")))
        res_hits = [r for r in yyp["resources"]
                    if r["id"]["path"].startswith("scripts/enum_decls")]
        check(len(res_hits) == 1,
              "(b) enum_decls registered exactly once in .yyp resources[] "
              "(got %d) — absence silently drops the script, enumlab-proven"
              % len(res_hits))
        if res_hits:
            rid = res_hits[0]["id"]
            check(rid["name"] == base_expected,
                  "(b) registered name == basename %r (got %r)"
                  % (base_expected, rid["name"]))
            check(rid["path"] == "scripts/%s/%s.yy" % (base_expected, base_expected),
                  "(b) registered path == scripts/%s/%s.yy (got %r)"
                  % (base_expected, base_expected, rid["path"]))
            check(os.path.isfile(os.path.join(YYP, rid["path"])),
                  "(b) registered path exists on disk")
        ro_hits = [e for e in ro["ResourceOrderSettings"]
                   if e["path"].startswith("scripts/enum_decls")]
        check(len(ro_hits) == 1,
              "(c) enum_decls registered exactly once in resource_order "
              "(got %d)" % len(ro_hits))
        if ro_hits:
            check(ro_hits[0]["name"] == base_expected,
                  "(c) resource_order name == basename %r (got %r)"
                  % (base_expected, ro_hits[0]["name"]))
            check(ro_hits[0]["path"] == "scripts/%s/%s.yy" % (base_expected, base_expected),
                  "(c) resource_order path consistent")

    # ------------------------------------------------------------------
    # (d) census — every script asset consistent, every script dir registered.
    # ------------------------------------------------------------------
    res_scripts = [r for r in yyp["resources"] if r["id"]["path"].startswith("scripts/")]
    res_names = [r["id"]["name"] for r in res_scripts]
    check(len(res_names) == len(set(res_names)),
          "(d) no duplicate script registrations in .yyp resources[] "
          "(%d entries, %d unique)" % (len(res_names), len(set(res_names))))

    census_bad = []
    disk_dirs = sorted(os.listdir(scripts_root))
    disk_dirs = [d for d in disk_dirs
                 if os.path.isdir(os.path.join(scripts_root, d))]
    registered_paths = {r["id"]["path"] for r in res_scripts}
    ro_by_path = {e["path"]: e for e in ro["ResourceOrderSettings"]
                  if e["path"].startswith("scripts/")}

    for d in disk_dirs:
        yy_file = os.path.join(scripts_root, d, d + ".yy")
        if not os.path.isfile(yy_file):
            census_bad.append((d, "missing %s.yy" % d))
            continue
        yy = parse_lenient(yy_file)
        rel = "scripts/%s/%s.yy" % (d, d)
        if yy.get("name") != d:
            census_bad.append((d, "internal name %r != basename %r"
                               % (yy.get("name"), d)))
        if rel not in registered_paths:
            census_bad.append((d, "NOT registered in .yyp resources[]"))
        else:
            entry = [r for r in res_scripts if r["id"]["path"] == rel][0]
            if entry["id"]["name"] != d:
                census_bad.append((d, "registered name %r != basename %r"
                                   % (entry["id"]["name"], d)))
        roe = ro_by_path.get(rel)
        if roe is None:
            census_bad.append((d, "NOT in resource_order"))
        elif roe["name"] != d:
            census_bad.append((d, "resource_order name %r != basename %r"
                               % (roe["name"], d)))
    check(not census_bad,
          "(d) census: every scripts/ asset consistent name==basename==registered "
          "+ registered in both .yyp and resource_order (%d dirs, bad %d%s)"
          % (len(disk_dirs), len(census_bad),
             ": " + repr(census_bad[:4]) if census_bad else ""))

    # ------------------------------------------------------------------
    # (e) inverse — no dangling script registrations.
    # ------------------------------------------------------------------
    dangling = [r["id"]["path"] for r in res_scripts
                if not os.path.isfile(os.path.join(YYP, r["id"]["path"]))]
    check(not dangling,
          "(e) no resources[] script entries point at missing files (%d)"
          % len(dangling))

    # ------------------------------------------------------------------
    for line in evidence:
        print(line)
    if failures:
        print("FAIL: %d check(s) failed" % len(failures))
        return 1
    print("PASS: all checks green (%d evidence lines)" % len(evidence))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("HARNESS ERROR: %r" % exc)
        sys.exit(2)
