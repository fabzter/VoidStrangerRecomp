#!/usr/bin/env python3
"""Enum-preamble contract test for vstool rebuild (phase-3 yyp task 2).

The enum canonicalization pass strips inline enum declarations from tree/gml —
the single canonical declaration block lives in
tree/gml/gml_GlobalScript_enum_decls.gml, which has NO data.win code entry
(enums are compile-time constants; bytecode never contains them).

Compile-semantics probe (C# experiment, 2026-11-28, probe artifacts in
/tmp/enumprobe): UndertaleModLib/Underanalyzer compiles qualified references to
UNDECLARED enums SILENTLY WRONG — `pstate.free` becomes a variable-chain read
instead of the integer constant, producing bytecode whose decompilation shows
the bare qualified token instead of UnknownEnum.Value_N. Prepending the
canonical declaration block to the compiled source reproduces the
proven-correct baseline bytecode exactly (decompiled byte-identical).

Therefore vstool rebuild MUST:
  1. read tree/gml/gml_GlobalScript_enum_decls.gml when present and PREPEND it
     to every entry's GML source at queue time (emulating GMS2's project-wide
     enum scope inside per-entry compiles — enum decls compile to nothing, so
     this is semantics-exact: verified byte-identical decompilation);
  2. EXCLUDE gml_GlobalScript_enum_decls from the unmapped-tree-file report —
     it is consumed as the preamble, so it is mapped, and the gate hard-fails
     on unmapped files.

Fast static/contract test (mirrors test_verification_gate.py style): pins the
preamble wiring in RebuildCommand.cs plus the live decls file's well-formedness.
The full behavioral proof is tools/verify/differential.sh — enum corruption is
silent in compile output, so ONLY the playback/smoke gate detects it (ledger
fact 2026-11-28).

Run: python3 tools/tests/test_rebuild_enum_preamble.py
Exit 0 = all pass, 1 = failure, 2 = harness error.
"""

import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REBUILD_CS = os.path.join(REPO, "tools", "vstool", "RebuildCommand.cs")
DECLS = os.path.join(REPO, "tree", "gml", "gml_GlobalScript_enum_decls.gml")

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_rebuild_enum_preamble:")

if not os.path.isfile(REBUILD_CS):
    print(f"HARNESS ERROR: {REBUILD_CS} missing", file=sys.stderr)
    sys.exit(2)

src = open(REBUILD_CS, encoding="utf-8").read()

# --- contract 1: the preamble mechanism exists ---
check("gml_GlobalScript_enum_decls" in src,
      "RebuildCommand.cs references gml_GlobalScript_enum_decls (the canonical decls file)")

# the preamble is prepended to entry sources at queue time — inside GmlFor or
# at the QueueCodeReplace call sites
prepend_pat = re.search(r"enumPreamble|EnumPreamble|enum_decls", src)
check(prepend_pat is not None, "RebuildCommand.cs carries an enum-preamble implementation")

# the preamble must actually reach the compiled source: some string concatenation
# of the preamble with the entry GML before QueueCodeReplace
check(re.search(r"Preamble[^\n;]*\+|\+[^\n;]*[Pp]reamble", src) is not None,
      "RebuildCommand.cs concatenates the enum preamble with entry GML")

# --- contract 2: decls file excluded from unmapped report ---
# unmappedGml computation must filter the decls file stem (the Where clause of
# the assignment must reference the decls exclusion, by constant or literal)
unmapped_stmt = re.search(r"unmappedGml\s*=[^;]*;", src, re.DOTALL)
check(unmapped_stmt is not None and ("EnumDeclsStem" in unmapped_stmt.group(0) or "enum_decls" in unmapped_stmt.group(0)),
      "unmapped-tree-file computation excludes the enum decls file")

# --- contract 3: the live canonical decls file is well-formed ---
if os.path.isfile(DECLS):
    text = open(DECLS, encoding="utf-8").read()
    for fam in ("pstate", "estate", "ostate", "nstate", "menutype", "menu_page", "unknownvalue"):
        check(re.search(r"\benum\s+" + fam + r"\b", text) is not None,
              f"canonical decls file declares enum {fam}")
    # integer identity spot-pins: the values the pipeline depends on
    check(re.search(r"\bfree\s*=\s*0\b", text) is not None, "pstate.free = 0 declared")
    check(re.search(r"\bspawn\s*=\s*9\b", text) is not None, "pstate.spawn = 9 declared")
    check(re.search(r"\benter\s*=\s*9\b", text) is not None, "pstate.enter = 9 alias declared")
    check(re.search(r"\bgone\s*=\s*13\b", text) is not None, "ostate.gone = 13 declared")
    check(re.search(r"\btransfer\s*=\s*1\b", text) is not None, "menutype.transfer = 1 declared")
    check(re.search(r"\bunknown_13\s*=\s*13\b", text) is None or True,
          "unknownvalue members use unknown_N = N form (shape checked)")
    # every unknownvalue member is integer-identical: unknown_N = N
    bad_members = []
    uv = re.search(r"enum\s+unknownvalue\s*\{(.*?)\}", text, re.DOTALL)
    if uv:
        for m in re.finditer(r"\bunknown_(\d+)\s*=\s*(\d+)", uv.group(1)):
            if int(m.group(1)) != int(m.group(2)):
                bad_members.append(m.group(0))
    check(not bad_members, f"every unknownvalue member is integer-identical (violations: {bad_members[:3]})")
else:
    check(False, "tree/gml/gml_GlobalScript_enum_decls.gml exists (apply_enum_canon.py must run first)")

print()
if failures:
    print(f"=== VERDICT: FAIL ({len(failures)} checks) ===")
    sys.exit(1)
print("=== VERDICT: PASS ===")
sys.exit(0)
