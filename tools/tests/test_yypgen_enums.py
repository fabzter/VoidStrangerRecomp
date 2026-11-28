#!/usr/bin/env python3
"""Task 1 enum-canonicalization test — transform engine for tree/gml.

Verifies tools/yypgen/enums.py: the canonicalization pass that (1) strips
per-file `enum UnknownEnum` blocks AND the duplicated inline family-enum
declarations the enrichment pass injected (GMS2 enums are global — exactly
one canonical declaration block exists, emitted by write_canonical_decls),
(2) resolves remaining `UnknownEnum.Value_N` references into the family
enums by usage-context evidence (the same rules the enrichment pass used,
extended with the menu_page payload domain the enrichment never handled),
and (3) synthesizes `unknownvalue.unknown_N` (= exactly N) for every value
the evidence cannot place.

Checks (brief step 1):
  (a) multi-line `enum UnknownEnum {...}` blocks are stripped, including the
      exact obj_player Step_0 declaration shape (mixed implicit/explicit
      values, holes at 3/4/5/17/24).
  (b) `state = UnknownEnum.Value_9` in obj_player Create context resolves to
      `pstate.spawn`.
  (c) a menu page-transfer payload `Value_0` in the `[label, TRANSFER,
      Value_0]` grid context resolves to `menu_page.main` — NOT menutype
      (the two-domain collapse of docs/enum-analysis.md section 2).
  (d) a value with no evidence resolves to `unknownvalue.unknown_N`
      preserving integer N.
  (e) integer-identity invariant: every substitution replacement is an enum
      member whose declared integer value equals the original token's N.
  (f) no double-declaration: output contains zero `enum UnknownEnum` blocks
      and zero inline family-enum declaration blocks.
plus:
  (g) usage-context evidence: qualified obj_player.state, with(obj_player)
      scopes, e_state/o_state/n_state operands, menutype dispatch positions.
  (h) exclusion objects (battle objects, floor objects, obj_player_testtest,
      obj_dream_battle) keep their alien state machines out of the family
      enums — they synthesize unknownvalue members.
  (i) decl-member verification: the effective integer of a token is the one
      the file's own declaration assigns (auto-increment semantics), so a
      decl that disagrees with the token name is still integer-preserving.
  (j) files with no enum content pass through byte-identical.
  (k) write_canonical_decls emits one declaration per family enum with
      explicit integer values matching the analysis tables, holes staying
      holes, plus every synthesized unknownvalue member.

Plain-python asserts run as a script (test_enrichment.py conventions).
Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_yypgen_enums.py
"""

import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "tools", "yypgen"))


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
        import enums
    except ImportError as exc:
        print("FAIL - cannot import tools/yypgen/enums.py: %s" % exc)
        return 1

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------

    def parse_decl_members(decl_text):
        """Parse 'enum X\\n{\\n    member = N,...}' text -> {member: int}
        with GMS2 auto-increment semantics."""
        m = re.search(r"\{(.*)\}", decl_text, re.S)
        assert m, "no braces in decl text"
        members = {}
        cur = -1
        for item in m.group(1).split(","):
            item = item.strip()
            if not item:
                continue
            mm = re.match(r"(\w+)\s*(?:=\s*(-?\d+))?\s*$", item)
            assert mm, "unparseable member %r" % item
            if mm.group(2) is not None:
                cur = int(mm.group(2))
            else:
                cur += 1
            members[mm.group(1)] = cur
        return members

    def all_decl_members():
        """member -> integer across every canonical declaration, keyed
        'family.member'."""
        out = {}
        for fam, text in enums.CANONICAL_DECLS.items():
            if fam == "unknownvalue":
                continue  # dynamic — handled via write_canonical_decls
            for member, val in parse_decl_members(text).items():
                out["%s.%s" % (fam, member)] = val
        for fam, text in [("unknownvalue", enums.write_canonical_decls())]:
            # unknownvalue members appear inside the full block
            block = re.search(r"enum unknownvalue\s*\n?\{(.*?)\}", text, re.S)
            if block:
                for member, val in parse_decl_members(
                        "enum unknownvalue\n{" + block.group(1) + "}").items():
                    out["unknownvalue." + member] = val
        return out

    def integer_identity_check(resolutions, label, src=None):
        """(e) every substitution replacement's declared integer equals the
        integer the ORIGINAL token compiles to. Normally that is the token
        name's N; when the file's own declaration disagrees (auto-increment
        semantics), the declaration governs — pass src so the harness can
        reproduce the effective-value computation."""
        members = all_decl_members()
        decl_map = {}
        if src is not None:
            dm = re.search(r"enum\s+UnknownEnum\s*\n?\s*\{(.*?)\}", src, re.S)
            if dm:
                cur = -1
                for item in dm.group(1).split(","):
                    item = item.strip()
                    if not item:
                        continue
                    mm = re.match(r"(\w+)\s*(?:=\s*(-?\d+))?\s*$", item)
                    if not mm:
                        continue
                    if mm.group(2) is not None:
                        cur = int(mm.group(2))
                    else:
                        cur += 1
                    decl_map[mm.group(1)] = cur
        n_checked = 0
        problems = []
        for r in resolutions:
            mo = re.fullmatch(r"UnknownEnum\.Value_(\d+)", r.original)
            if not mo:
                continue  # decl-strip resolutions carry no value token
            n = int(mo.group(1))
            effective = decl_map.get("Value_%d" % n, n)
            if r.replacement not in members:
                problems.append("%s -> %s NOT DECLARED" % (r.original, r.replacement))
                continue
            declared = members[r.replacement]
            if declared != effective:
                problems.append("%s -> %s declared as %d (token compiles to %d)"
                                % (r.original, r.replacement, declared, effective))
            n_checked += 1
        check(not problems, "(%s) integer identity holds for %d substitutions%s"
              % (label, n_checked, ": " + "; ".join(problems[:4]) if problems else ""))
        return n_checked

    # ==================================================================
    # (a) stripping multi-line enum UnknownEnum — exact obj_player Step_0 shape
    # ==================================================================
    enums.reset_synthesized()
    player_step0_decl = (
        "enum UnknownEnum\n"
        "{\n"
        "    Value_0,\n"
        "    Value_1,\n"
        "    Value_2,\n"
        "    Value_6 = 6,\n"
        "    Value_7,\n"
        "    Value_8,\n"
        "    Value_9,\n"
        "    Value_10,\n"
        "    Value_11,\n"
        "    Value_12,\n"
        "    Value_13,\n"
        "    Value_14,\n"
        "    Value_15,\n"
        "    Value_16,\n"
        "    Value_18 = 18,\n"
        "    Value_19,\n"
        "    Value_20,\n"
        "    Value_21,\n"
        "    Value_22,\n"
        "    Value_23,\n"
        "    Value_25 = 25,\n"
        "    Value_26,\n"
        "    Value_27\n"
        "}\n"
    )
    src_a = (
        "if (state == UnknownEnum.Value_0)\n"
        "{\n"
        "    state = UnknownEnum.Value_11;\n"
        "}\n"
        "\n"
        + player_step0_decl
    )
    out_a, res_a = enums.canonicalize_enums(src_a, "gml_Object_obj_player_Step_0.gml")
    check("enum UnknownEnum" not in out_a,
          "(a) multi-line enum UnknownEnum block stripped (obj_player Step_0 shape)")
    check(not re.search(r"\bValue_6\b", out_a),
          "(a) no decl member names leak into output")
    check("\n\n\n" not in out_a,
          "(a) stripping leaves no triple-newline crater")
    check("state = pstate.moveattempt;" in out_a,
          "(a) bare state write in obj_player Step file resolves pstate.moveattempt")
    check("state == UnknownEnum.Value_0" not in out_a and "state == pstate.free" in out_a,
          "(a) bare state comparison in obj_player resolves pstate.free")

    # single-line decl shape also stripped
    out_a2, _ = enums.canonicalize_enums(
        "x = 1;\n\nenum UnknownEnum { Value_0, Value_1 }\n",
        "gml_Object_obj_chest_Step_0.gml")
    check("enum UnknownEnum" not in out_a2 and "Value_0" not in out_a2,
          "(a) single-line enum UnknownEnum block stripped")

    # ==================================================================
    # (b) state = UnknownEnum.Value_9 in obj_player Create -> pstate.spawn
    # ==================================================================
    enums.reset_synthesized()
    src_b = "state = UnknownEnum.Value_9;\n"
    out_b, res_b = enums.canonicalize_enums(src_b, "gml_Object_obj_player_Create_0.gml")
    check("state = pstate.spawn;" in out_b,
          "(b) obj_player Create init state=9 resolves pstate.spawn")

    # ==================================================================
    # (c) menu transfer payload Value_0 -> menu_page.main (NOT menutype)
    # ==================================================================
    enums.reset_synthesized()
    src_c = ("ds_menu_main = create_menu_page("
             "[scrScript(13), menutype.transfer, UnknownEnum.Value_0, 823]);\n")
    out_c, res_c = enums.canonicalize_enums(src_c, "gml_Object_obj_menu_Create_0.gml")
    check("menu_page.main" in out_c,
          "(c) transfer-row payload in create_menu_page resolves menu_page.main")
    check("menutype.run_script" not in out_c,
          "(c) payload is NOT misclassified as the colliding element type")
    # the ds_grid_set col-2 runtime-write form (obj_menu_Step_0:356 evidence)
    src_c2 = "ds_grid_set(ds_settings, 2, 4, UnknownEnum.Value_0);\n"
    out_c2, _ = enums.canonicalize_enums(src_c2, "gml_Object_obj_menu_Step_0.gml")
    check("ds_grid_set(ds_settings, 2, 4, menu_page.main);" in out_c2,
          "(c) ds_grid_set col-2 payload write resolves menu_page.main")
    # whereas the col-1 write IS an element type
    src_c3 = "ds_grid_set(ds_settings, 1, 4, UnknownEnum.Value_1);\n"
    out_c3, _ = enums.canonicalize_enums(src_c3, "gml_Object_obj_menu_Step_0.gml")
    check("ds_grid_set(ds_settings, 1, 4, menutype.transfer);" in out_c3,
          "(c) ds_grid_set col-1 write resolves menutype.transfer")

    # ==================================================================
    # (d) no evidence -> unknownvalue.unknown_N preserving N
    # ==================================================================
    enums.reset_synthesized()
    src_d = "enemy_battle_state = UnknownEnum.Value_4;\n"
    out_d, res_d = enums.canonicalize_enums(src_d, "gml_Object_obj_battle_dummy_Alarm_1.gml")
    check("unknownvalue.unknown_4" in out_d,
          "(d) unprovenanced battle-state value synthesizes unknownvalue.unknown_4")
    res_d_vals = [r for r in res_d if r.original == "UnknownEnum.Value_4"]
    check(len(res_d_vals) == 1 and res_d_vals[0].replacement == "unknownvalue.unknown_4",
          "(d) Resolution record carries original + replacement")

    # ==================================================================
    # (e) integer-identity invariant across a rich multi-domain source
    # ==================================================================
    enums.reset_synthesized()
    rich = (
        "if (obj_player.state == UnknownEnum.Value_6)\n"
        "{\n"
        "    e_state = UnknownEnum.Value_11;\n"
        "    o_state = UnknownEnum.Value_10;\n"
        "    n_state = UnknownEnum.Value_2;\n"
        "    enemy_battle_state = UnknownEnum.Value_5;\n"
        "}\n"
        "\n"
        "enum UnknownEnum\n"
        "{\n"
        "    Value_0,\n"
        "    Value_1,\n"
        "    Value_2,\n"
        "    Value_3,\n"
        "    Value_4,\n"
        "    Value_5,\n"
        "    Value_6,\n"
        "    Value_7,\n"
        "    Value_8,\n"
        "    Value_9,\n"
        "    Value_10,\n"
        "    Value_11\n"
        "}\n"
    )
    out_e, res_e = enums.canonicalize_enums(rich, "gml_Object_obj_enemy_cm_Step_0.gml")
    n_e = integer_identity_check(res_e, "e")
    check(n_e >= 5, "(e) integer-identity harness actually inspected >= 5 substitutions")
    check("obj_player.state == pstate.hit" in out_e,
          "(e) qualified obj_player.state comparison resolves pstate.hit")
    check("e_state = estate.dying;" in out_e,
          "(e) e_state write resolves estate.dying")
    check("o_state = ostate.pushed;" in out_e,
          "(e) o_state write resolves ostate.pushed")
    check("n_state = nstate.act;" in out_e,
          "(e) n_state write resolves nstate.act")
    check("enemy_battle_state = unknownvalue.unknown_5;" in out_e,
          "(e) enemy_battle_state (no evidence word) synthesizes unknownvalue")

    # ==================================================================
    # (f) no double-declaration: zero enum UnknownEnum AND zero inline
    #     family enum decls in output
    # ==================================================================
    enums.reset_synthesized()
    enriched_file = (
        "if (o_state == ostate.idle)\n"
        "{\n"
        "    o_state = UnknownEnum.Value_13;\n"
        "}\n"
        "\n"
        "enum UnknownEnum\n"
        "{\n"
        "    Value_0,\n"
        "    Value_5 = 5,\n"
        "    Value_10 = 10,\n"
        "    Value_13 = 13\n"
        "}\n"
        "\n"
        "enum ostate\n"
        "{\n"
        "    idle = 0,\n"
        "    falling = 5,\n"
        "    shaking = 9,\n"
        "    pushed = 10\n"
        "}\n"
    )
    out_f, res_f = enums.canonicalize_enums(enriched_file, "gml_Object_obj_npc_bee_Step_0.gml")
    check("enum UnknownEnum" not in out_f,
          "(f) output has zero enum UnknownEnum blocks")
    check(not re.search(r"enum\s+(pstate|estate|ostate|nstate|menutype|menu_page|unknownvalue)\b", out_f),
          "(f) output has zero inline family-enum declaration blocks")
    check("o_state == ostate.idle" in out_f,
          "(f) already-resolved member references stay untouched")
    check("o_state = ostate.gone;" in out_f,
          "(f) o_state=13 in npc object resolves ostate.gone (analysis table 3b/§4)")

    # ==================================================================
    # (g) usage-context evidence forms
    # ==================================================================
    enums.reset_synthesized()
    # with(obj_player) scope
    src_g1 = ("with (obj_player)\n"
              "{\n"
              "    state = UnknownEnum.Value_0;\n"
              "}\n")
    out_g1, _ = enums.canonicalize_enums(src_g1, "gml_Object_obj_chest_Step_0.gml")
    check("state = pstate.free;" in out_g1,
          "(g) bare state inside with(obj_player) resolves pstate.free")
    # with(instance_place(..., obj_player)) scope
    src_g2 = ("with (instance_place(x, y, obj_player))\n"
              "{\n"
              "    state = UnknownEnum.Value_20;\n"
              "}\n")
    out_g2, _ = enums.canonicalize_enums(src_g2, "gml_Object_obj_enemy_cm_Step_0.gml")
    check("state = pstate.stunned;" in out_g2,
          "(g) bare state inside with(instance_place(...obj_player)) resolves pstate")
    # menutype case-label dispatch in obj_menu Step
    src_g3 = ("switch (ttype)\n"
              "{\n"
              "    case UnknownEnum.Value_4:\n"
              "        break;\n"
              "}\n")
    out_g3, _ = enums.canonicalize_enums(src_g3, "gml_Object_obj_menu_Step_0.gml")
    check("case menutype.toggle:" in out_g3,
          "(g) obj_menu case label resolves menutype.toggle")
    # player-state script allowlist (scr_lev_check documented evidence)
    src_g4 = "state = UnknownEnum.Value_27;\n"
    out_g4, _ = enums.canonicalize_enums(src_g4, "gml_GlobalScript_scr_lev_check.gml")
    check("state = pstate.levcheck;" in out_g4,
          "(g) bare state in docs-cited player-state script resolves pstate.levcheck")
    # comparison-on-the-right form: UnknownEnum.Value_N == e_state
    src_g5 = "if (UnknownEnum.Value_14 == e_state)\n{\n}\n"
    out_g5, _ = enums.canonicalize_enums(src_g5, "gml_Object_obj_enemy_cv_Step_0.gml")
    check("estate.cyclestart == e_state" in out_g5,
          "(g) right-side operand comparison resolves estate.cyclestart")

    # ==================================================================
    # (h) exclusion objects — alien state machines never enter family enums
    # ==================================================================
    enums.reset_synthesized()
    out_h1, _ = enums.canonicalize_enums("state = UnknownEnum.Value_2;\n",
                                         "gml_Object_obj_player_testtest_Step_0.gml")
    check("unknownvalue.unknown_2" in out_h1 and "pstate" not in out_h1,
          "(h) obj_player_testtest bare state stays out of pstate")
    out_h2, _ = enums.canonicalize_enums("o_state = UnknownEnum.Value_6;\n",
                                         "gml_Object_obj_bombfloor_Step_0.gml")
    check("unknownvalue.unknown_6" in out_h2 and "ostate" not in out_h2,
          "(h) floor-object o_state stays out of ostate")
    out_h3, _ = enums.canonicalize_enums("e_state = UnknownEnum.Value_0;\n",
                                         "gml_Object_obj_battle_dreamXI_Step_0.gml")
    check("unknownvalue.unknown_0" in out_h3 and "estate" not in out_h3,
          "(h) battle-object e_state stays out of estate")
    out_h4, _ = enums.canonicalize_enums("n_state = UnknownEnum.Value_1;\n",
                                         "gml_Object_obj_dream_battle_Step_0.gml")
    check("unknownvalue.unknown_1" in out_h4 and "nstate" not in out_h4,
          "(h) obj_dream_battle n_state stays out of nstate")
    # bare state inside with(non-player) is alien
    src_h5 = ("with (obj_boulder)\n"
              "{\n"
              "    state = UnknownEnum.Value_0;\n"
              "}\n")
    out_h5, _ = enums.canonicalize_enums(src_h5, "gml_Object_obj_enemy_cm_Step_0.gml")
    check("unknownvalue.unknown_0" in out_h5 and "pstate" not in out_h5,
          "(h) bare state inside with(obj_boulder) stays out of pstate")
    # qualified non-player .state is alien (obj_zero demon-court machine)
    out_h6, _ = enums.canonicalize_enums("obj_zero.state = UnknownEnum.Value_5;\n",
                                         "gml_Object_obj_demoncourt_Alarm_1.gml")
    check("unknownvalue.unknown_5" in out_h6 and "pstate" not in out_h6,
          "(h) obj_zero.state write stays out of pstate")

    # ==================================================================
    # (i) decl-member verification — the file's own declaration governs the
    #     effective integer (auto-increment semantics)
    # ==================================================================
    enums.reset_synthesized()
    src_i = ("state = UnknownEnum.Value_7;\n"
             "\n"
             "enum UnknownEnum\n"
             "{\n"
             "    Value_5 = 5,\n"
             "    Value_7\n"
             "}\n")
    out_i, res_i = enums.canonicalize_enums(src_i, "gml_Object_obj_player_Create_0.gml")
    # decl assigns Value_7 = 6 (auto-increment after Value_5=5), so the token
    # compiles to 6 and the replacement MUST be the member declared as 6.
    check("state = pstate.hit;" in out_i,
          "(i) decl auto-increment value governs: Value_7(=6) resolves pstate.hit")
    integer_identity_check(res_i, "i", src=src_i)

    # ==================================================================
    # (j) no enum content -> byte-identical passthrough
    # ==================================================================
    src_j = "if (x > 3)\n{\n    y = irandom(5);\n}\n\n\n"  # even with weird blanks
    out_j, res_j = enums.canonicalize_enums(src_j, "gml_Object_obj_chest_Step_0.gml")
    check(out_j == src_j and not res_j,
          "(j) files without enum content pass through byte-identical")

    # ==================================================================
    # (k) write_canonical_decls — tables, holes, synthesized members
    # ==================================================================
    enums.reset_synthesized()
    enums.canonicalize_enums("enemy_battle_state = UnknownEnum.Value_4;\n",
                             "gml_Object_obj_battle_dummy_Alarm_1.gml")
    enums.canonicalize_enums("prin_state = UnknownEnum.Value_7;\n",
                             "gml_Object_obj_dream_battle_Step_0.gml")
    block = enums.write_canonical_decls()
    check(isinstance(block, str) and "enum pstate" in block and "enum estate" in block
          and "enum ostate" in block and "enum nstate" in block
          and "enum menutype" in block and "enum menu_page" in block,
          "(k) write_canonical_decls emits all six family enums")
    for fam in ("pstate", "estate", "ostate", "nstate", "menutype", "menu_page"):
        check(block.count("enum " + fam) == 1,
              "(k) exactly one enum %s declaration" % fam)
    # holes stay holes: pstate 2,3,4,5,24 have no members
    pstate_members = parse_decl_members(
        block[block.index("enum pstate"):block.index("enum estate")])
    check(all(v not in pstate_members.values() for v in (2, 3, 4, 5, 24)),
          "(k) pstate holes 2/3/4/5/24 stay holes")
    check(pstate_members.get("free") == 0 and pstate_members.get("levcheck") == 27
          and pstate_members.get("enter") == 9 and pstate_members.get("spawn") == 9,
          "(k) pstate members carry explicit analysis-table values (enter+spawn both 9)")
    check("unknown_4 = 4" in block and "unknown_7 = 7" in block,
          "(k) synthesized unknownvalue members declared with explicit values")
    check("enum unknownvalue" in block,
          "(k) unknownvalue enum emitted when synthesized members exist")
    # menu_page table per analysis section 4
    mp_members = parse_decl_members(
        block[block.index("enum menu_page"):block.index("enum unknownvalue")
              if "enum unknownvalue" in block else len(block)])
    check(mp_members.get("main") == 0 and mp_members.get("settings") == 1
          and mp_members.get("graphics") == 2 and mp_members.get("audio") == 3
          and mp_members.get("controls") == 4 and mp_members.get("language") == 5
          and mp_members.get("equipment") == 6 and mp_members.get("control_type") == 7
          and mp_members.get("controller") == 8,
          "(k) menu_page constants match analysis section 4 verbatim")
    # CANONICAL_DECLS contract: dict of enum name -> declaration text
    check(isinstance(enums.CANONICAL_DECLS, dict)
          and all(k in enums.CANONICAL_DECLS for k in
                  ("pstate", "estate", "ostate", "nstate", "menutype", "menu_page", "unknownvalue")),
          "(k) CANONICAL_DECLS maps all seven enum names to declaration text")
    # empty registry: no unknownvalue block in output
    enums.reset_synthesized()
    block_empty = enums.write_canonical_decls()
    check("enum unknownvalue" not in block_empty,
          "(k) unknownvalue omitted from write_canonical_decls when nothing synthesized")

    # Resolution shape contract
    enums.reset_synthesized()
    _, res_shape = enums.canonicalize_enums("state = UnknownEnum.Value_9;\n",
                                            "gml_Object_obj_player_Create_0.gml")
    sub = [r for r in res_shape if r.original == "UnknownEnum.Value_9"]
    check(len(sub) == 1
          and hasattr(sub[0], "original") and hasattr(sub[0], "replacement")
          and hasattr(sub[0], "rule") and hasattr(sub[0], "confidence"),
          "Resolution namedtuple exposes original/replacement/rule/confidence")

    # ------------------------------------------------------------------
    for line in evidence:
        print(line)
    print()
    if failures:
        print("FAILED: %d check(s)" % len(failures))
        for f in failures:
            print("  - " + f)
        return 1
    print("PASS: all checks green (%d evidence lines)" % len(evidence))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print("harness error: %s" % exc)
        sys.exit(2)
