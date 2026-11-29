#!/usr/bin/env python3
"""Enum canonicalization corpus test — tree/gml post-apply invariants.

Verifies the LIVE canonical tree after tools/yypgen/apply_enum_canon.py ran
(phase-3 yyp task 2). Unlike test_enrichment.py (which tests the enrichment
pass on a scratch copy), this test pins the invariants of the canonicalized
corpus itself:

  (a) zero `UnknownEnum` anywhere in tree/gml — no `enum UnknownEnum`
      declaration, no `UnknownEnum.Value_N` reference, in any .gml file.
  (b) exactly ONE file corpus-wide contains `enum pstate` — the canonical
      declarations file tree/gml/gml_GlobalScript_enum_decls.gml — and it is
      also the only file containing `enum estate`, `enum ostate`,
      `enum nstate`, `enum menutype`, `enum menu_page`, `enum unknownvalue`,
      plus the six task-9 semantic families `battlestate`, `bstate`,
      `courtstate`, `fstate`, `e5state`, `tstate`.
      (GMS2 enums are global: inline duplicates are compile-fatal.)
  (c) every `unknownvalue.unknown_N` referenced anywhere in the corpus has a
      matching member declaration `unknown_N = N` (the integer-identity
      contract) inside the canonical decls file, AND every qualified
      `<family>.<member>` reference for any family resolves to a member
      actually declared in that family's canonical declaration.
  (d) the canonical decls file declares exactly the thirteen enums (the six
      original families + unknownvalue + the six task-9 semantic families),
      each exactly once.
  (e) byte-identity of untouched files: every .gml file NOT recorded in the
      enum_canon provenance either byte-matches its decompiled extraction or
      reverse-enriches byte-exact through the enrichment reverse map — the
      canonicalization must not have touched a single byte outside its
      recorded file set.
  (f) hardlink/inode topology: no file the canon pass wrote shares an inode
      with its decompiled/ extraction source (atomic replace-write per tree
      rules — truncate-in-place would corrupt extraction provenance).
  (g) provenance: tree/gml/_enrichment.json carries an `enum_canon` section
      recording engine identity, timestamp, counts, and per-file sha256
      pre/post pairs; every post-hash matches the live tree bytes (regression
      anchor: any drift of a canonicalized file away from what the pass wrote
      fails loudly).
  (h) idempotency/fixed-point: re-transforming the live tree in memory
      changes nothing (canonicalize_enums is a fixed point on canonicalized
      output — a non-fixed-point would mean residual strippable content).
      The canonical decls file itself is EXCLUDED from this check: it is
      outside the transform's domain by construction (the apply pass never
      feeds it to the engine), and the engine strips family declarations
      indiscriminately — feeding the decls file to it is operator error,
      not residual strippable content.

  (i) unknownvalue residue confinement: every surviving unknownvalue
      reference is confined to the documented residue set — values {5, 9, 10}
      only, and only in obj_player_testtest_Step_0's `with(all)` e_state
      broadcast lines or obj_menu_Create_0's dead special-row payload
      (enum-analysis.md §6). Everything else promoted to semantic families.
  (j) decls drift guard: the live canonical decls file byte-matches the
      enums.py tables render (write_canonical_decls with the beautified
      unknownvalue membership) — hand-edits to the decls file fail loudly.
      Provenance layering (task 9): enum_beautify records its own section in
      _enrichment.json; its post-hashes anchor the live bytes for files it
      rewrote, with enum_canon's anchors governing the rest.

Counts are never hardcoded: expectations derive from the corpus itself and
the provenance record (Ledger Ruling 1).

Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_enum_canon_corpus.py
"""

import hashlib
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")
GML = os.path.join(TREE, "gml")
DECOMPILED = os.path.join(REPO, "decompiled")
ENTRIES = os.path.join(DECOMPILED, "code", "CodeEntries")
DECLS_NAME = "gml_GlobalScript_enum_decls.gml"
FAMILIES = ["pstate", "estate", "ostate", "nstate", "menutype", "menu_page", "unknownvalue",
           "battlestate", "bstate", "courtstate", "fstate", "e5state", "tstate"]
# task-9 beautification: the unknownvalue family is slimmed to the permanent
# residue {5, 9, 10} (enum-analysis.md §6); everything else is promoted into
# the six semantic families below.
RESIDUE_VALUES = {5, 9, 10}
RESIDUE_FILES = {
    "gml_Object_obj_player_testtest_Step_0.gml",
    "gml_Object_obj_menu_Create_0.gml",
}

sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))
sys.path.insert(0, os.path.join(REPO, "tools", "treebuilder"))


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def main():
    failures = []
    evidence = []

    def ok(msg):
        evidence.append(msg)

    def bad(msg):
        failures.append(msg)

    if not os.path.isdir(GML):
        print(f"HARNESS ERROR: tree/gml missing at {GML}", file=sys.stderr)
        return 2

    try:
        import enums as canon_mod
    except Exception as ex:
        print(f"HARNESS ERROR: cannot import tools/yypgen/enums.py: {ex}", file=sys.stderr)
        return 2

    reverse_fn = None
    try:
        import enrich as enrich_mod
        reverse_fn = enrich_mod.reverse_enrich_bytes
    except Exception:
        pass

    # ------------------------------------------------------------------
    # corpus scan (single pass — collect every per-file fact once)
    # ------------------------------------------------------------------
    all_gml = sorted(f for f in os.listdir(GML) if f.endswith(".gml"))
    if len(all_gml) < 1000:
        bad(f"corpus scan found only {len(all_gml)} .gml files — vacuous scan guard tripped")

    unknownenum_files = []
    family_decl_locations = {fam: [] for fam in FAMILIES}
    unknownvalue_refs = {}          # int -> count of references corpus-wide
    unknownvalue_positions = {}     # (file, value) -> count (residue confinement evidence)
    qualified_refs = {}             # "family.member" -> count corpus-wide
    corpus = {}             # name -> bytes (reused by later checks)
    for name in all_gml:
        data = read_bytes(os.path.join(GML, name))
        corpus[name] = data
        text = data.decode("utf-8", errors="replace")
        if "UnknownEnum" in text:
            unknownenum_files.append(name)
        for fam in FAMILIES:
            if re.search(r"\benum\s+" + fam + r"\b", text):
                family_decl_locations[fam].append(name)
        for m in re.finditer(r"\bunknownvalue\.unknown_(\d+)\b", text):
            v = int(m.group(1))
            unknownvalue_refs[v] = unknownvalue_refs.get(v, 0) + 1
            key = (name, v)
            unknownvalue_positions[key] = unknownvalue_positions.get(key, 0) + 1
        for m in re.finditer(
                r"\b(pstate|estate|ostate|nstate|menutype|menu_page|battlestate|bstate|"
                r"courtstate|fstate|e5state|tstate)\.(\w+)\b", text):
            ref = m.group(1) + "." + m.group(2)
            qualified_refs[ref] = qualified_refs.get(ref, 0) + 1

    # (a) zero UnknownEnum corpus-wide
    if unknownenum_files:
        bad(f"(a) {len(unknownenum_files)} files still contain 'UnknownEnum' "
            f"(first: {unknownenum_files[0]})")
    else:
        ok(f"(a) zero 'UnknownEnum' tokens across {len(all_gml)} .gml files")

    # (b) exactly one file carries each enum declaration — the canonical decls file
    decls_path = os.path.join(GML, DECLS_NAME)
    if not os.path.isfile(decls_path):
        bad(f"(b) canonical decls file missing: tree/gml/{DECLS_NAME}")
    for fam in FAMILIES:
        locs = family_decl_locations[fam]
        if locs == [DECLS_NAME]:
            ok(f"(b) exactly one file declares enum {fam}: {DECLS_NAME}")
        elif not locs:
            bad(f"(b) no file declares enum {fam} — the canonical decls file is incomplete")
        else:
            bad(f"(b) enum {fam} declared in {len(locs)} files "
                f"(first: {locs[0]}) — must be exactly one ({DECLS_NAME}); "
                "inline duplicates are compile-fatal in GMS2")

    # (c) every referenced unknownvalue.unknown_N declared with integer identity,
    #     plus generalized: every qualified family.member reference resolves to a
    #     declared member of that family's canonical declaration.
    missing_decls = []
    undeclared_refs = []
    decls_text = ""
    declared_members = {}   # family -> {member: int}
    if os.path.isfile(decls_path):
        decls_text = read_bytes(decls_path).decode("utf-8")
        uv_match = re.search(r"enum\s+unknownvalue\s*\{(.*?)\}", decls_text, re.DOTALL)
        declared = {}
        if uv_match:
            for m in re.finditer(r"\bunknown_(\d+)\s*=\s*(\d+)", uv_match.group(1)):
                declared[int(m.group(1))] = int(m.group(2))
        for v in sorted(unknownvalue_refs):
            if v not in declared:
                missing_decls.append(f"unknown_{v} referenced {unknownvalue_refs[v]}x but not declared")
            elif declared[v] != v:
                missing_decls.append(f"unknown_{v} declared as {declared[v]} — integer identity broken "
                                     f"(must be {v})")
        # generalized member declarations per family (single-line brace body;
        # member list entries are 'name = N' with commas)
        for fam in FAMILIES:
            fm = re.search(r"enum\s+" + fam + r"\s*\n?\{(.*?)\}", decls_text, re.DOTALL)
            members = {}
            if fm:
                cur = -1
                for item in fm.group(1).split(","):
                    item = item.strip()
                    if not item:
                        continue
                    mm = re.match(r"(\w+)\s*(?:=\s*(-?\d+))?\s*$", item)
                    if not mm:
                        continue
                    cur = int(mm.group(2)) if mm.group(2) is not None else cur + 1
                    members[mm.group(1)] = cur
            declared_members[fam] = members
    if missing_decls:
        bad(f"(c) unknownvalue declaration gaps: {'; '.join(missing_decls[:5])}")
    elif unknownvalue_refs:
        ok(f"(c) all {len(unknownvalue_refs)} distinct unknownvalue.unknown_N references "
           f"have integer-identical declarations")
    else:
        ok("(c) no unknownvalue references in corpus (nothing to declare)")
    for ref, count in sorted(qualified_refs.items()):
        fam, member = ref.split(".", 1)
        if member not in declared_members.get(fam, {}):
            undeclared_refs.append(f"{ref} referenced {count}x but not declared in enum {fam}")
    if undeclared_refs:
        bad(f"(c) {len(undeclared_refs)} qualified references have no declared member: "
            f"{'; '.join(undeclared_refs[:5])}")
    elif qualified_refs:
        ok(f"(c) all {len(qualified_refs)} distinct qualified family.member references "
           "resolve to declared members")

    # (d) decls file declares exactly the seven enums, each once
    if decls_text:
        for fam in FAMILIES:
            n = len(re.findall(r"\benum\s+" + fam + r"\b", decls_text))
            if n != 1:
                bad(f"(d) canonical decls file declares enum {fam} {n} times (must be 1)")
        other_enums = re.findall(r"\benum\s+(\w+)\b", decls_text)
        extras = sorted(set(other_enums) - set(FAMILIES))
        if extras:
            bad(f"(d) canonical decls file declares unexpected enums: {extras}")
        if not any(f.startswith("(d)") for f in failures):
            ok(f"(d) canonical decls file declares exactly the {len(FAMILIES)} enums, each once "
               f"({len(decls_text)} bytes)")

    # ------------------------------------------------------------------
    # provenance-driven checks (e/f/g)
    # ------------------------------------------------------------------
    enrich_map_path = os.path.join(GML, "_enrichment.json")
    enrich_files = {}
    canon_prov = None
    beautify_prov = None
    if os.path.isfile(enrich_map_path):
        try:
            emap = json.load(open(enrich_map_path))
            enrich_files = emap.get("files", {})
            canon_prov = emap.get("enum_canon")
            beautify_prov = emap.get("enum_beautify")
        except Exception as ex:
            bad(f"(g) _enrichment.json unreadable: {ex}")
    else:
        bad("(g) tree/gml/_enrichment.json missing — no provenance record at all")

    canon_files = {}
    beautify_files = {}
    if canon_prov is None:
        bad("(g) _enrichment.json has no 'enum_canon' section — apply_enum_canon.py "
            "has not run (or did not record provenance)")
    else:
        for key in ("engine", "applied_at", "files"):
            if key not in canon_prov:
                bad(f"(g) enum_canon provenance missing key '{key}'")
        canon_files = canon_prov.get("files", {})
        counts = canon_prov.get("counts", {})
        if canon_files:
            ok(f"(g) enum_canon provenance present: engine={canon_prov.get('engine')}, "
               f"{len(canon_files)} files recorded, counts={counts}")
        if counts.get("files_transformed") is not None and \
                counts["files_transformed"] != len(canon_files):
            bad(f"(g) provenance counts.files_transformed={counts['files_transformed']} "
                f"but {len(canon_files)} per-file entries recorded")

    # task-9 layering: enum_beautify must exist (the promotions are part of the
    # canonical state), its files must be a SUBSET of enum_canon's (unknownvalue
    # tokens only exist where the canon pass synthesized them), and its
    # post-hashes anchor the live bytes for its files.
    if beautify_prov is None:
        bad("(g) _enrichment.json has no 'enum_beautify' section — apply_enum_beautify.py "
            "has not run (task 9 incomplete)")
    else:
        for key in ("engine", "applied_at", "files"):
            if key not in beautify_prov:
                bad(f"(g) enum_beautify provenance missing key '{key}'")
        beautify_files = beautify_prov.get("files", {})
        outside = sorted(set(beautify_files) - set(canon_files))
        if outside:
            bad(f"(g) {len(outside)} beautify-touched files are NOT in enum_canon provenance "
                f"(first: {outside[0]}) — layering invariant broken: unknownvalue tokens only "
                "exist where the canon pass synthesized them")
        elif beautify_files:
            ok(f"(g) enum_beautify provenance present: {len(beautify_files)} files, all layered "
               "on top of enum_canon")
        bcounts = beautify_prov.get("counts", {})
        if bcounts.get("files_transformed") is not None and \
                bcounts["files_transformed"] != len(beautify_files):
            bad(f"(g) beautify counts.files_transformed={bcounts['files_transformed']} "
                f"but {len(beautify_files)} per-file entries recorded")

    # (e) byte-identity of untouched files + (f) inode topology + (g) hash anchors
    untouched_divergent = []
    hash_mismatches = []
    inode_violations = []
    n_byte_identical = 0
    n_reverse_enriched = 0
    n_canon_anchored = 0
    for name in all_gml:
        if name == DECLS_NAME:
            continue  # synthesized file — no extraction counterpart
        tree_bytes = corpus[name]
        src_path = os.path.join(ENTRIES, name)
        tree_path = os.path.join(GML, name)
        extraction = read_bytes(src_path) if os.path.isfile(src_path) else None

        if name in canon_files or name in beautify_files:
            # canon/beautify-touched: verify the post-hash anchor and inode topology.
            # Layering rule: a file the beautify pass rewrote is anchored by the
            # BEAUTIFY post-hash (the canon post-hash documents the intermediate
            # pre-beautify state by design); otherwise the canon anchor governs.
            if name in beautify_files:
                post = beautify_files[name].get("sha256_post")
            else:
                post = canon_files[name].get("sha256_post")
            if post and post != sha256(tree_bytes):
                hash_mismatches.append(name)
            if extraction is not None and os.path.isfile(tree_path):
                if os.path.samefile(tree_path, src_path):
                    inode_violations.append(name)
            n_canon_anchored += 1
            continue

        # canon-untouched: must be byte-identical to extraction, or
        # reverse-enrichable byte-exact through the enrichment map
        if extraction is not None and tree_bytes == extraction:
            n_byte_identical += 1
        elif name in enrich_files and reverse_fn is not None:
            try:
                restored = reverse_fn(tree_bytes, enrich_files[name])
            except Exception:
                restored = None
            if restored == extraction:
                n_reverse_enriched += 1
            else:
                untouched_divergent.append(name + " (reverse-enrich mismatch)")
        else:
            untouched_divergent.append(name)

    if untouched_divergent:
        bad(f"(e) {len(untouched_divergent)} files OUTSIDE the canon/beautify provenance diverge "
            f"from extraction provenance (first: {untouched_divergent[0]}) — a pass touched "
            "bytes it did not record")
    else:
        ok(f"(e) all canon-untouched files provenance-clean: {n_byte_identical} byte-identical, "
           f"{n_reverse_enriched} reverse-enriched byte-exact")
    if hash_mismatches:
        bad(f"(g) {len(hash_mismatches)} canon-touched files drifted from their recorded "
            f"sha256_post (first: {hash_mismatches[0]}) — tree mutated after the apply pass")
    elif canon_files:
        ok(f"(g) all {n_canon_anchored} canon-touched files match their recorded sha256_post anchors")
    if inode_violations:
        bad(f"(f) {len(inode_violations)} canon-written files share an inode with decompiled/ "
            f"(first: {inode_violations[0]}) — replace-write violated, extraction provenance corrupt")
    elif canon_files:
        ok(f"(f) all {n_canon_anchored} canon-written files are inode-independent of decompiled/")

    # (h) fixed-point: canonicalize_enums is a no-op on the canonicalized corpus
    if DECLS_NAME in corpus:
        canon_mod.reset_synthesized()
        nonfixed = []
        checked = 0
        for name in all_gml:
            if name == DECLS_NAME:
                continue  # outside the transform's domain — the apply pass never feeds it to the engine
            text = corpus[name].decode("utf-8", errors="replace")
            new_text, _ = canon_mod.canonicalize_enums(text, name)
            checked += 1
            if new_text != text:
                nonfixed.append(name)
        if nonfixed:
            bad(f"(h) canonicalize_enums is NOT a fixed point on the corpus: {len(nonfixed)} files "
                f"would transform again (first: {nonfixed[0]}) — residual strippable content")
        else:
            ok(f"(h) fixed-point verified: canonicalize_enums is a no-op on all {checked} files")

    # (i) unknownvalue residue confinement (enum-analysis.md §6): every surviving
    #     unknownvalue reference is one of the permanent residue values {5, 9, 10}
    #     and lives in a documented residue context — testtest's with(all) e_state
    #     broadcast lines or the menu's dead special-row payload.
    residue_violations = []
    for (name, v), count in sorted(unknownvalue_positions.items()):
        if v not in RESIDUE_VALUES:
            residue_violations.append(
                f"{name}: unknown_{v} referenced {count}x — not in residue values {sorted(RESIDUE_VALUES)}")
        elif name not in RESIDUE_FILES:
            residue_violations.append(
                f"{name}: unknown_{v} referenced {count}x — not a residue file")
    # line-context precision inside the residue files: in testtest every residue
    # reference must sit on an e_state line (the with(all) broadcast); in the menu
    # file it must sit on the ds_menu_main row line.
    for name in RESIDUE_FILES:
        if name not in corpus:
            continue
        text = corpus[name].decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if "unknownvalue" not in line:
                continue
            if name.startswith("gml_Object_obj_player_testtest"):
                if "e_state" not in line:
                    residue_violations.append(
                        f"{name}:{lineno}: unknownvalue reference outside the e_state broadcast lines")
            elif "ds_menu_main" not in line:
                residue_violations.append(
                    f"{name}:{lineno}: unknownvalue reference outside the ds_menu_main row")
    if residue_violations:
        bad(f"(i) unknownvalue residue confinement violated: {'; '.join(residue_violations[:5])}")
    else:
        ok(f"(i) unknownvalue confined to the documented residue "
           f"(values {sorted(unknownvalue_refs)} in {sorted(set(n for n, _ in unknownvalue_positions))})")

    # (j) decls drift guard: the live decls file byte-matches the enums.py tables
    #     render with the residue unknownvalue membership — hand-edits fail loudly.
    if decls_text:
        canon_mod.reset_synthesized()
        try:
            rendered = canon_mod.write_beautified_decls()
        except AttributeError:
            rendered = None
            bad("(j) enums.py has no write_beautified_decls() — task-9 implementation missing")
        if rendered is not None:
            if decls_text == rendered:
                ok(f"(j) canonical decls file byte-matches the enums.py render "
                   f"({len(rendered)} bytes)")
            else:
                # pinpoint the first divergence for the failure message
                k = next((i for i, (a, b) in enumerate(zip(decls_text, rendered)) if a != b),
                         min(len(decls_text), len(rendered)))
                bad(f"(j) canonical decls file diverges from the enums.py render at byte {k} "
                    f"(live {len(decls_text)}B vs render {len(rendered)}B) — hand-edit or stale tables")

    verdict = "PASS" if not failures else "FAIL"
    result = {
        "verdict": verdict,
        "evidence": evidence,
        "failures": failures,
    }
    result_path = os.path.join(REPO, "out", "enum-canon-corpus-result.json")
    os.makedirs(os.path.dirname(result_path), exist_ok=True)
    with open(result_path, "w") as f:
        json.dump(result, f, indent=2)

    print(f"\n=== VERDICT: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for f_ in failures:
        print(f"  - {f_}")
    print(f"result json: {result_path}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
