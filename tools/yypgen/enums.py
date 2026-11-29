#!/usr/bin/env python3
"""Enum canonicalization engine — phase-3 yyp task 1.

The compile gate for the GameMaker .yyp project: GMS2 enums are global once
declared anywhere, so the corpus as it stands CANNOT compile — 142 files
still carry UTMT's synthetic per-file `enum UnknownEnum { Value_N ... }`
blocks, and the task-6 enrichment pass additionally injected per-file copies
of the semantic family-enum declarations (`enum pstate` in 199 files,
`enum ostate` in 146, ...) which are duplicate global declarations.

This module canonicalizes one file at a time, IN MEMORY:

  1. STRIP every inline enum declaration — both `enum UnknownEnum` and the
     per-family duplicates. The single canonical declaration block lives in
     exactly one script file (write_canonical_decls output, injected by the
     apply pass), so every declaration is stripped regardless.
  2. RESOLVE remaining `UnknownEnum.Value_N` references into the family
     enums by usage-context evidence — the same rules the enrichment pass
     used (tools/treebuilder/enrich.py, vendored here because yypgen must
     not depend on the frozen treebuilder layer), extended with the
     `menu_page` payload domain the enrichment never handled:
       - `obj_player.state` (qualified, or bare `state` inside the documented
         player object family / player-state scripts / with(obj_player)
         scopes) -> pstate
       - `e_state` -> estate   (except battle/test objects — alien machines)
       - `o_state` -> ostate   (except floor objects — alien floorstate)
       - `n_state` -> nstate   (except obj_dream_battle — prin machine)
       - obj_menu element-type positions (grid column 1) -> menutype
       - obj_menu page-transfer payloads/indices (TRANSFER-row position 2,
         ds_grid_set column-2 enum writes) -> menu_page   [THE §2 WARNING:
         these two domains collapse onto the same UnknownEnum tokens in the
         decompilation — classifying a payload as menutype is the #1 risk]
  3. SYNTHESIZE `unknownvalue.unknown_N` for everything the evidence cannot
     place. Conservative-then-improve (design spec, user decision
     2026-11-28): the catch-all compiles, is behaviorally identical by
     construction, and the task-9 improvement pass can reassign members
     freely because enums compile to bare integers.

INTEGER-IDENTITY INVARIANT (semantic-critical): every replacement for
`UnknownEnum.Value_N` is an enum member whose declared value is exactly the
integer the ORIGINAL token compiles to — normally N, but the file's own
declaration governs when it disagrees (auto-increment semantics; verified
consistent across the corpus per docs/enum-analysis.md, defensive use only).
The downstream correctness gate is a byte-level data.win differential test;
any integer drift fails it.

Interfaces:
  canonicalize_enums(src, file_id) -> (new_src, [Resolution, ...])
  CANONICAL_DECLS: dict enum name -> declaration text (static families;
      unknownvalue rendered empty — use write_canonical_decls for the real
      block including synthesized members)
  write_canonical_decls() -> the single enum-declaration GML block to inject
  reset_synthesized() -> clears the cross-file unknownvalue registry
  python3 tools/yypgen/enums.py --dry-run --gml tree/gml
      corpus dry-run: transforms every file in memory, prints the report.
"""

import argparse
import os
import re
import sys
from collections import namedtuple

Resolution = namedtuple("Resolution", ["original", "replacement", "rule", "confidence"])

# ---------------------------------------------------------------------------
# Canonical enum tables — docs/enum-analysis.md §4 transcribed as data.
# confidence: proven  = tabled in the analysis (★★★☆☆ or better evidence)
#             provisional = tabled but thinly evidenced (★★☆☆☆ / artifact-suspect)
#             synthesized = unknownvalue catch-all member
#
# pstate 9 has TWO members: `enter` (analysis §4 name, already referenced by
# enriched corpus files — those references stay untouched per rule 1) and
# `spawn` (the name the task brief pins for new resolutions). Both declare
# the same integer 9; GMS2 enum members may share values.
#
# ostate 13 `gone` is INCLUDED (★★☆☆☆ in the analysis). The enrichment pass
# excluded it as a cosmetic choice (name confidence); canonicalization is not
# renaming — ostate.gone compiles to exactly 13 either way, and §3b documents
# the gone semantics across the letter/door/npc pushable family. Integer
# identity is unaffected by the choice; semantic value favors inclusion.
# ---------------------------------------------------------------------------

FAMILY_TABLES = {
    "pstate": {
        0: "free", 1: "sword", 6: "hit", 7: "pushstun", 8: "falling",
        9: "spawn", 10: "turnend", 11: "moveattempt", 12: "bouldertalk",
        13: "attackstart", 14: "attackrecover", 15: "dying", 16: "nocontrol",
        17: "frozen", 18: "chest", 19: "talk", 20: "stunned", 21: "sleep",
        22: "itemget", 23: "stumble", 25: "petrified", 26: "itemgetlocust",
        27: "levcheck",
        # holes 2,3,4,5,24 stay holes (analysis §1/§5: never used anywhere)
    },
    "estate": {
        0: "idle", 6: "act", 9: "attackcooldown", 11: "dying", 12: "falling",
        14: "cyclestart", 15: "skip", 17: "pushing",
    },
    "ostate": {
        0: "idle", 5: "falling", 9: "shaking", 10: "pushed", 13: "gone",
        # floor-object meanings 0/6/7/8/14 are a SEPARATE unrated enum
        # (analysis §3b footnote / §5.4) — floor objects are excluded below
    },
    "nstate": {
        0: "idle", 1: "moving", 2: "act", 3: "hit", 4: "falling", 7: "gone",
    },
    "menutype": {
        0: "run_script", 1: "transfer", 2: "slider", 3: "cycler", 4: "toggle",
        5: "keybind", 6: "locked", 7: "special", 8: "padbind",
        # 9 is NOT an element type — page-constant leak, analysis §2 warning
    },
    "menu_page": {
        # analysis §4 "plus a separate menu_page constant set" — verbatim.
        # Transfer targets are artifact-suspect (audio/graphics swapped vs
        # array order, §2 warning); integer identity holds regardless.
        0: "main", 1: "settings", 2: "graphics", 3: "audio", 4: "controls",
        5: "language", 6: "equipment", 7: "control_type", 8: "controller",
    },
}

# Alias members: canonical decl must satisfy every reference already in the
# enriched corpus (they stay untouched). pstate.enter=9 is the analysis §4
# name the enrichment pass emitted; spawn=9 is the brief-pinned resolution
# name for the same state.
FAMILY_ALIASES = {
    "pstate": {9: ["enter"]},
}

# value -> canonical member used for NEW resolutions (aliases never win).
def _resolve_member(family, value):
    return FAMILY_TABLES[family].get(value)

# ---------------------------------------------------------------------------
# Exclusion lists and evidence allowlists — vendored verbatim from
# tools/treebuilder/enrich.py (same rules the enrichment used, brief rule 2).
# ---------------------------------------------------------------------------

ESTATE_EXCLUDE_OBJECTS = {
    "obj_battle_dreamXI", "obj_battle_dummy", "obj_battle_lev",
    "obj_dreamIII_battle", "obj_dream_battle", "obj_enemy_5",
    "obj_player_testtest",
}
OSTATE_EXCLUDE_OBJECTS = {
    "obj_glassfloor", "obj_bombfloor", "obj_explofloor",
}
NSTATE_EXCLUDE_OBJECTS = {
    "obj_dream_battle",
}
PLAYER_FAMILY_OBJECTS = {"obj_player", "obj_player_intro", "obj_player_add"}

PLAYER_STATE_SCRIPT_FILES = {
    "gml_GlobalScript_scr_lev_check.gml",
    "gml_GlobalScript_scr_can_enemy_act.gml",
    "gml_GlobalScript_scr_knocks_cancelled.gml",
}

MENU_DISPATCH_FILES = {
    "gml_Object_obj_menu_Step_0.gml",
    "gml_Object_obj_menu_Draw_0.gml",
}

# ---------------------------------------------------------------------------
# Canonical declaration text — the single global block.
# ---------------------------------------------------------------------------

_FAMILY_ORDER = ["pstate", "estate", "ostate", "nstate", "menutype", "menu_page"]


def _render_enum(name, value_to_names):
    """Render one enum declaration. value_to_names: {int: [member, ...]},
    first name per value is canonical, rest are aliases."""
    lines = ["enum " + name, "{"]
    values = sorted(value_to_names)
    members = []
    for v in values:
        for member in value_to_names[v]:
            members.append((member, v))
    for i, (member, v) in enumerate(members):
        comma = "," if i < len(members) - 1 else ""
        lines.append("    %s = %d%s" % (member, v, comma))
    lines.append("}")
    return "\n".join(lines)


def _family_value_to_names(family):
    v2n = {}
    for v, member in sorted(FAMILY_TABLES[family].items()):
        names = [member] + list(FAMILY_ALIASES.get(family, {}).get(v, []))
        v2n[v] = names
    return v2n


def _render_unknownvalue(synthesized):
    v2n = {v: ["unknown_%d" % v] for v in sorted(synthesized)}
    return _render_enum("unknownvalue", v2n)


CANONICAL_DECLS = {fam: _render_enum(fam, _family_value_to_names(fam)) for fam in _FAMILY_ORDER}
CANONICAL_DECLS["unknownvalue"] = _render_enum("unknownvalue", {})

# cross-file registry of synthesized unknownvalue integers (module-level:
# enums are global, the registry is inherently corpus-global).
_SYNTHESIZED = set()


def reset_synthesized():
    """Clear the unknownvalue synthesis registry (test isolation)."""
    _SYNTHESIZED.clear()


def write_canonical_decls():
    """The single enum-declaration GML block to inject into the project.
    Includes every family enum plus unknownvalue when — and only when — the
    corpus synthesized members (an empty enum body is pointless and risks
    compiler pickiness)."""
    blocks = [CANONICAL_DECLS[fam] for fam in _FAMILY_ORDER]
    if _SYNTHESIZED:
        blocks.append(_render_unknownvalue(_SYNTHESIZED))
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# Task-9 enum beautification — semantic promotion of the unknownvalue residue.
#
# The canon pass synthesized unknownvalue.unknown_N conservatively; the census
# of the live corpus (310 references in 59 files, per-value counts matching
# docs/enum-analysis.md §6 exactly) resolves into SIX INDEPENDENT small-int
# state machines plus a permanent residue. These tables are the evidence
# tables the beautification pass applies; the derivation chain (per-member
# evidence strength, the pstate-lineage argument for tstate, the floor-state
# chain for fstate, ...) lives in docs/enum-analysis.md §6.
#
# INTEGER IDENTITY is the only correctness contract: every promoted member's
# declared integer equals the unknownvalue token it replaces (enums compile
# to bare integers — the rewrite is semantics-neutral by construction, and
# the data.win differential + boot gates prove it end-to-end).
# ---------------------------------------------------------------------------

BEAUTIFY_TABLES = {
    # enemy_battle_state (battle dummy/dreamXI/lev/dreamIII clones) and
    # prin_state (obj_dream_battle) — ONE machine proven by identical
    # transition logic, taunt-table ordering, and the 4-vs-6 damage split
    # (normal vs berserk heavy hit) in every clone's Alarm_5.
    "battlestate": {
        0: "intro", 1: "wait", 2: "exhausted", 3: "charge", 4: "attack",
        5: "defeat", 6: "berserk", 7: "stalemate",
    },
    # obj_baal/obj_cifer/obj_zero `.state` — the demon-court boss machine,
    # driven by obj_demoncourt's alarms and the two end cutscenes.
    # `exit` rejected (GML statement keyword) — leave/leavestart instead.
    "bstate": {
        0: "idle", 1: "leavestart", 2: "perform", 3: "posestart",
        4: "leave", 5: "arrive", 6: "pose", 7: "hidden",
    },
    # obj_court backdrop curtain machine — vestigial (obj_court is never
    # placed in any room) but behaviorally unambiguous in its Step event.
    "courtstate": {0: "opening", 2: "closing", 6: "open", 7: "closed"},
    # fragile floor tiles (glassfloor/bombfloor/explofloor o_state) — the
    # "separate unrated floor enum" the canon analysis §3b footnote/§5-q4 excluded.
    "fstate": {0: "intact", 6: "triggered", 7: "reset", 8: "shatter", 14: "exploding"},
    # obj_enemy_5's private e_state machine. idle/dying mirror estate
    # deliberately (same integer AND same meaning); contest is a dead
    # vestigial devour branch (never written, `other` meaningless in Step).
    "e5state": {0: "idle", 8: "contest", 10: "hit", 11: "dying"},
    # obj_player_testtest — the prototype pstate. Exact integer+behavior
    # matches with shipping pstate for 0/1/6/8/9 (free/attack/hit/falling/
    # spawn) and 2-5 are THE PSTATE HOLES: the four directional move states
    # the prototype's discrete grid movement used before shipping movement
    # became free/continuous (answers enum-analysis §5.1).
    "tstate": {
        0: "free", 1: "attack", 2: "move_right", 3: "move_left", 4: "move_up",
        5: "move_down", 6: "hit", 7: "blocked", 8: "falling", 9: "spawn",
    },
}

# Declaration order: the original six byte-identical first, then unknownvalue
# (slimmed to the residue), then the six semantic families. unknownvalue
# directly after menu_page preserves the historical block layout (and the
# test harness invariant that the menu_page slice ends at enum unknownvalue).
BEAUTIFY_FAMILY_ORDER = ["battlestate", "bstate", "courtstate", "fstate", "e5state", "tstate"]

# Permanent residue — the references that NEVER promote (docs §6):
#   unknown_5 x7 + unknown_10 x1: obj_player_testtest's `with(all) { e_state = ... }`
#       broadcasts — machineless test-harness poking at every instance.
#   unknown_9 x1: obj_menu_Create_0's special-row payload — dead data, the
#       execute branch ignores the payload entirely.
RESIDUE_UNKNOWNVALUES = (5, 9, 10)

# File -> family classification. Every file not listed keeps its unknownvalue
# references untouched (fail-closed: the apply pass aborts if a live
# reference escapes both classification and the residue context).
_BATTLE_CLONES = ("obj_battle_dummy", "obj_battle_dreamXI", "obj_battle_lev",
                  "obj_dreamIII_battle", "obj_dream_battle")
_FLOOR_OBJECTS = ("obj_glassfloor", "obj_bombfloor", "obj_explofloor")
_BOSS_OBJECTS = ("obj_baal", "obj_cifer", "obj_zero")
# demoncourt conductor alarms + the end cutscenes that write the bosses'
# state inside with() — same bstate machine, NOT their own.
_BSTATE_EXTRAS = {
    "gml_Object_obj_demoncourt_Alarm_1.gml",
    "gml_Object_obj_demoncourt_Alarm_3.gml",
    "gml_Object_obj_demoncourt_Alarm_5.gml",
    "gml_Object_obj_demoncourt_Alarm_8.gml",
    "gml_Object_obj_cutscene_grayend_Step_0.gml",
    "gml_Object_obj_cutscene_lillie_end_Step_0.gml",
}


def beautify_family(filename):
    """The semantic family this file's unknownvalue references promote to,
    or None when the file carries no promotable references. Per-file uniform
    classification verified against the live corpus census (59 files, 310
    refs): every file's unknownvalue uses interact with exactly one machine,
    except obj_player_testtest_Step_0 (line-split — see beautify_line_family)
    and obj_menu_Create_0 (pure residue)."""
    if filename in _BSTATE_EXTRAS:
        return "bstate"
    if filename == "gml_GlobalScript_scr_chainreaction.gml":
        return "fstate"  # reads ibombfloor.o_state — the floor machine
    obj = object_family(filename)
    if obj is None:
        return None
    if obj in _BATTLE_CLONES:
        return "battlestate"
    if obj in _BOSS_OBJECTS:
        return "bstate"
    if obj in _FLOOR_OBJECTS:
        return "fstate"
    if obj == "obj_court":
        return "courtstate"
    if obj == "obj_enemy_5":
        return "e5state"
    if obj == "obj_player_testtest":
        return "tstate"
    return None


def beautify_line_family(filename, line_text):
    """Line-level refinement for the ONE mixed file, obj_player_testtest's
    Step event: references on lines interacting with `e_state` are the
    with(all) broadcast writes — machineless test-harness poking, they stay
    unknownvalue forever (docs §6). Everything else in the file is the
    prototype player machine (tstate)."""
    family = beautify_family(filename)
    if family == "tstate" and object_family(filename) == "obj_player_testtest" \
            and "e_state" in line_text:
        return None
    return family


def write_beautified_decls():
    """The post-beautification canonical declaration block: the original six
    families byte-identical, unknownvalue slimmed to the permanent residue,
    then the six semantic families. This render is the single source of truth
    for tree/gml/gml_GlobalScript_enum_decls.gml — the corpus test pins the
    live decls file byte-equal to it."""
    blocks = [CANONICAL_DECLS[fam] for fam in _FAMILY_ORDER]
    blocks.append(_render_unknownvalue(sorted(RESIDUE_UNKNOWNVALUES)))
    for fam in BEAUTIFY_FAMILY_ORDER:
        v2n = {v: [member] for v, member in sorted(BEAUTIFY_TABLES[fam].items())}
        blocks.append(_render_enum(fam, v2n))
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------------------
# lexical machinery — vendored from tools/treebuilder/enrich.py.
# (yypgen is the new pipeline layer; the treebuilder layer is frozen.
#  The pass is one-shot — duplication beats cross-layer coupling.)
# ---------------------------------------------------------------------------

def mask_strings(text):
    """Replace string-literal CONTENTS with spaces, preserving length and
    offsets. The quote characters are kept. Comments are masked too."""
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == '"':
                    break
                j += 1
            for k in range(i + 1, min(j, n)):
                out[k] = " "
            i = j + 1
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            j = text.find("\n", i)
            if j == -1:
                j = n
            for k in range(i, j):
                out[k] = " "
            i = j
        elif c == "/" and i + 1 < n and text[i + 1] == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out)


def parse_enum_decl(masked, pos):
    """Parse 'enum UnknownEnum { ... }' at masked[pos:]. Returns
    (start, end_inclusive_close, member_map) or None. member_map maps
    member name -> integer value (auto-increment semantics)."""
    m = re.match(r"enum\s+UnknownEnum\s*\{", masked[pos:])
    if not m:
        return None
    start = pos
    brace_open = pos + m.end() - 1
    depth = 0
    j = brace_open
    while j < len(masked):
        if masked[j] == "{":
            depth += 1
        elif masked[j] == "}":
            depth -= 1
            if depth == 0:
                break
        j += 1
    close = j
    body = masked[brace_open + 1:close]
    members = {}
    cur = -1
    for item in body.split(","):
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
        members[mm.group(1)] = cur
    return (start, close, members)


def find_with_regions(masked):
    """Return list of (start, end, target_expr) for every with-statement body."""
    regions = []
    for m in re.finditer(r"\bwith\s*\(", masked):
        pstart = masked.index("(", m.start())
        depth = 0
        j = pstart
        while j < len(masked):
            if masked[j] == "(":
                depth += 1
            elif masked[j] == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        target = masked[pstart + 1:j].strip()
        k = j + 1
        while k < len(masked) and masked[k] in " \t\r\n":
            k += 1
        if k >= len(masked):
            continue
        if masked[k] == "{":
            depth = 0
            bstart = k
            while k < len(masked):
                if masked[k] == "{":
                    depth += 1
                elif masked[k] == "}":
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            regions.append((bstart, k + 1, target))
        else:
            depth = 0
            sstart = k
            while k < len(masked):
                ch = masked[k]
                if ch in "({[":
                    depth += 1
                elif ch in ")}]":
                    depth -= 1
                elif ch == ";" and depth == 0:
                    break
                k += 1
            regions.append((sstart, k, target))
    return regions


def innermost_with(regions, pos):
    """Target expr of the tightest enclosing with-region, or None."""
    best = None
    for start, end, target in regions:
        if start <= pos < end:
            if best is None or (end - start) < best[0]:
                best = (end - start, target)
    return best[1] if best else None


OBJ_FILE_RE = re.compile(
    r"gml_Object_(obj_[A-Za-z0-9_]+?)_(?:Create|Step|Draw|Alarm|Other|Destroy|Collision|"
    r"KeyPress|KeyRelease|CleanUp|RoomStart|RoomEnd|Gesture|Async|PreCreate|Broadcast)")


def object_family(filename):
    m = OBJ_FILE_RE.match(filename)
    return m.group(1) if m else None


def matching_bracket(masked, start):
    """Given masked[start] == '[', return index of matching ']'."""
    if start >= len(masked) or masked[start] != "[":
        return None
    depth = 0
    j = start
    while j < len(masked):
        if masked[j] == "[":
            depth += 1
        elif masked[j] == "]":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return None


def parse_array_elements(masked, start):
    """Top-level comma-separated element spans of the array literal starting
    at masked[start] == '['. Returns [(start,end), ...] stripped."""
    close = matching_bracket(masked, start)
    if close is None:
        return []
    elems = []
    depth = 0
    cur_start = start + 1
    j = start + 1
    while j < close:
        ch = masked[j]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            elems.append((cur_start, j))
            cur_start = j + 1
        j += 1
    if cur_start < close:
        elems.append((cur_start, close))
    stripped = []
    for s, e in elems:
        while s < e and masked[s] in " \t\r\n":
            s += 1
        while e > s and masked[e - 1] in " \t\r\n":
            e -= 1
        stripped.append((s, e))
    return stripped


def in_any_span(pos, spans):
    return any(s <= pos < e for s, e in spans)


def menu_row_spans(masked):
    """Spans of create_menu_page row-array elements, as a list of rows; each
    row is the list of its element spans. Used for BOTH the element-type
    (position 1) and the page-payload (position 2) classification — the
    two-domain collapse of analysis §2 means position alone decides."""
    rows = []
    for m in re.finditer(r"\bcreate_menu_page\s*\(", masked):
        i = masked.index("(", m.start())
        depth = 1
        j = i + 1
        while j < len(masked) and depth >= 1:
            ch = masked[j]
            if ch == "[":
                elems = parse_array_elements(masked, j)
                close = matching_bracket(masked, j)
                if elems:
                    rows.append(elems)
                j = (close + 1) if close is not None else (j + 1)
                continue
            if ch in "({":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "}":
                depth -= 1
            j += 1
    return rows


def transfer_payload_spans(masked, rows):
    """Spans (start,end) of position-2 payload elements inside rows whose
    position-1 element type is a PAGE TRANSFER. The type position is already
    canonicalized (`menutype.transfer`) in enriched files, but may still be
    the raw `UnknownEnum.Value_1` token in un-enriched input — both signify
    transfer. Only transfer-row payloads are page ids (analysis §2)."""
    spans = []
    for elems in rows:
        if len(elems) < 3:
            continue
        tstart, tend = elems[1]
        type_text = masked[tstart:tend].strip()
        if type_text == "menutype.transfer" or type_text == "UnknownEnum.Value_1":
            spans.append(elems[2])
    return spans


# ---------------------------------------------------------------------------
# classification — evidence rules (enrichment parity + menu_page extension)
# ---------------------------------------------------------------------------

ESTATE_WORD = r"(?:\w+\.)?e_state"
OSTATE_WORD = r"(?:\w+\.)?o_state"
NSTATE_WORD = r"(?:\w+\.)?n_state"
QUAL_PLAYER_STATE_RE = re.compile(r"obj_player(?:_intro|_add)?\.state")

RULE_DOMAIN_CONFIDENCE = {
    "pstate": "proven",
    "estate": "proven",
    "ostate": "proven",
    "nstate": "proven",
    "menutype": "proven",
    # transfer targets are artifact-suspect (analysis §2: audio/graphics
    # swapped vs array order) — integer-preserving either way.
    "menu_page": "provisional",
}


def classify_use(masked, mstart, mend, filename, with_regions, payload_spans, type_spans):
    """Classify one UnknownEnum.Value_N use. Returns (domain, why) or (None, why).
    Same rules the enrichment pass used, plus the menu_page payload domain."""
    line_start = masked.rfind("\n", 0, mstart) + 1
    line_end = masked.find("\n", mend)
    if line_end == -1:
        line_end = len(masked)
    before = masked[line_start:mstart]
    after = masked[mend:line_end]

    # ---- menu page-transfer payloads (analysis §2 dual-domain warning).
    # Checked FIRST: inside create_menu_page rows the payload position would
    # otherwise fall to the generic operand scan and misresolve.
    if payload_spans and in_any_span(mstart, payload_spans):
        return "menu_page", "create_menu_page transfer-row payload (page id)"

    # ---- menu element-type positions inside create_menu_page rows
    if type_spans and in_any_span(mstart, type_spans):
        return "menutype", "create_menu_page element-type position"

    # ---- case labels in obj_menu Step/Draw: element-type dispatch ----
    if filename in MENU_DISPATCH_FILES and re.search(r"\bcase\s*$", before):
        return "menutype", "menu element-type dispatch case label"

    # ---- ds_grid col-1 comparisons in obj_menu Step/Draw ----
    if filename in MENU_DISPATCH_FILES:
        if re.search(r"ds_grid_get\s*\(\s*\w+\s*,\s*1\s*,.+\)\s*(?:==|!=|<=|>=|<|>)\s*$", before):
            return "menutype", "menu column-1 element-type comparison"

    if filename.startswith("gml_Object_obj_menu_") or filename == "gml_GlobalScript_scr_loadmenu.gml":
        # ---- ds_grid_set(_, 1, _, UnknownEnum) — column-1 element-type write
        if re.search(r"ds_grid_set\s*\(\s*\w+\s*,\s*1\s*,\s*[^,]+,\s*$", before):
            return "menutype", "menu column-1 element-type write"
        # ---- ds_grid_set(_, 2, _, UnknownEnum) — column-2 payload write.
        # Enum tokens in the payload column are page constants: the only
        # enum-valued payloads exist on TRANSFER rows (RUN_SCRIPT payloads
        # are strings, slider/cycler/toggle payloads are strings, keybind
        # payloads are strings). obj_menu_Step_0:349-356 is the documented
        # smoking gun — the row is converted to TRANSFER one line above.
        if re.search(r"ds_grid_set\s*\(\s*\w+\s*,\s*2\s*,\s*[^,]+,\s*$", before):
            return "menu_page", "menu column-2 transfer payload write (page id)"

    # ---- state-machine operand shapes ----
    left_m = re.search(r"([\w.\[\]]+)\s*(==|!=|<=|>=|<|>)\s*$", before)
    right_m = re.match(r"\s*(==|!=|<=|>=|<|>)\s*([\w.\[\]]+)", after)
    assign_m = re.search(r"([\w.\[\]]+)\s*=(?![=<>])\s*$", before)

    operand = None
    if left_m:
        operand = left_m.group(1)
    elif right_m:
        operand = right_m.group(2)
    elif assign_m:
        operand = assign_m.group(1)

    if operand is not None:
        op = re.sub(r"\[[^\]]*\]", "", operand)  # strip array indexing
        if QUAL_PLAYER_STATE_RE.fullmatch(op):
            return "pstate", "qualified obj_player.state access"
        if re.fullmatch(ESTATE_WORD, op):
            obj = object_family(filename)
            if obj in ESTATE_EXCLUDE_OBJECTS:
                return None, "e_state in excluded object %s (alien state machine)" % obj
            return "estate", "e_state enemy-state access"
        if re.fullmatch(OSTATE_WORD, op):
            obj = object_family(filename)
            if obj in OSTATE_EXCLUDE_OBJECTS:
                return None, "o_state in excluded floor object %s" % obj
            return "ostate", "o_state pushable-state access"
        if re.fullmatch(NSTATE_WORD, op):
            obj = object_family(filename)
            if obj in NSTATE_EXCLUDE_OBJECTS:
                return None, "n_state in excluded object %s" % obj
            return "nstate", "n_state npc-state access"
        if re.fullmatch(r"state", op):
            obj = object_family(filename)
            wtarget = innermost_with(with_regions, mstart)
            if wtarget:
                wt = wtarget.strip()
                if re.fullmatch(r"obj_player(?:_intro|_add)?", wt):
                    return "pstate", "bare state inside with(obj_player*)"
                if re.fullmatch(r"instance_(?:place|position)\s*\(.*obj_player(?:_intro|_add)?\s*\)\s*", wt):
                    return "pstate", "bare state inside with(instance_place(...obj_player))"
                return None, "bare state inside with(%s) — not player-family" % wtarget
            if obj in PLAYER_FAMILY_OBJECTS:
                return "pstate", "bare state in player-family object %s" % obj
            if filename in PLAYER_STATE_SCRIPT_FILES:
                return "pstate", "bare state in player-state script %s (docs-cited)" % filename
            return None, "bare state outside player family — alien state machine"
        if re.fullmatch(r"\w+\.state", op):
            return None, "qualified .state of non-player object"
    return None, "no unambiguous state-shaped operand context"


# ---------------------------------------------------------------------------
# the canonicalization transform
# ---------------------------------------------------------------------------

# enum declaration blocks to strip: UnknownEnum plus every family duplicate
# the enrichment pass injected. Bodies never nest braces (member lists only).
ENUM_BLOCK_RE = re.compile(
    r"enum\s+(?:UnknownEnum|pstate|estate|ostate|nstate|menutype|menu_page|unknownvalue)"
    r"\s*\n?\s*\{[^{}]*\}\n?")


def find_enum_blocks(masked):
    """(start, end_exclusive, enum_name) for every strippable enum block."""
    out = []
    for m in ENUM_BLOCK_RE.finditer(masked):
        name = re.match(r"enum\s+(\w+)", m.group(0)).group(1)
        out.append((m.start(), m.end(), name))
    return out


def canonicalize_enums(src, file_id):
    """Canonicalize one GML file IN MEMORY. Returns (new_src, resolutions).

    resolutions: one Resolution per substitution — member resolutions carry
    the original `UnknownEnum.Value_N` token in .original; declaration-strip
    resolutions carry the stripped block text in .original, rule
    'decl-strip', confidence 'mechanical'. All offsets decisions happen
    against the ORIGINAL text; edits are spliced in one pass."""
    masked = mask_strings(src)
    edits = []      # (start, end_exclusive, replacement, rule, confidence)
    covered = []    # occupied regions for overlap protection

    def add(start, end, repl, rule, confidence):
        for s, e in covered:
            if start < e and end > s:
                return False
        edits.append((start, end, repl, rule, confidence))
        covered.append((start, end))
        return True

    # ---- pass 0: declaration blocks ------------------------------------
    # UnknownEnum decls are parsed for their member map BEFORE stripping —
    # the file's own declaration governs the effective integer of each
    # token (auto-increment semantics). Family decls are pure duplicates.
    blocks = find_enum_blocks(masked)
    unknown_members = {}
    for bstart, bend, name in blocks:
        if name == "UnknownEnum":
            parsed = parse_enum_decl(masked, bstart)
            if parsed:
                unknown_members.update(parsed[2])
    for bstart, bend, name in blocks:
        add(bstart, bend, "", "decl-strip", "mechanical")

    # ---- pass 1: reference classification -------------------------------
    with_regions = find_with_regions(masked)
    rows = menu_row_spans(masked)
    payload_spans = transfer_payload_spans(masked, rows)
    type_spans = [elems[1] for elems in rows if len(elems) >= 2]

    use_pat = re.compile(r"UnknownEnum\.Value_(\d+)")
    block_spans = [(b[0], b[1]) for b in blocks]

    for m in use_pat.finditer(masked):
        if in_any_span(m.start(), block_spans):
            continue  # inside the declaration being stripped anyway
        nominal = int(m.group(1))
        token_name = "Value_%d" % nominal
        # effective integer: the file's own declaration governs when present
        # and disagreeing — corpus-verified consistent, this is defensive.
        effective = unknown_members.get(token_name, nominal)
        domain, why = classify_use(masked, m.start(), m.end(), file_id,
                                   with_regions, payload_spans, type_spans)
        if domain is not None and effective in FAMILY_TABLES[domain]:
            member = _resolve_member(domain, effective)
            repl = "%s.%s" % (domain, member)
            add(m.start(), m.end(), repl, domain, RULE_DOMAIN_CONFIDENCE[domain])
        else:
            _SYNTHESIZED.add(effective)
            repl = "unknownvalue.unknown_%d" % effective
            add(m.start(), m.end(), repl, "unknownvalue", "synthesized")

    if not edits:
        return src, []

    # ---- splice: reconstruct against original offsets --------------------
    edits.sort(key=lambda e: e[0])
    out = []
    resolutions = []
    pos = 0
    for start, end, repl, rule, confidence in edits:
        out.append(src[pos:start])
        out.append(repl)
        resolutions.append(Resolution(
            original=src[start:end],
            replacement=repl,
            rule=rule,
            confidence=confidence,
        ))
        pos = end
    out.append(src[pos:])
    new_src = "".join(out)

    # ---- whitespace hygiene at strip junctions ---------------------------
    # Stripping a trailing decl block leaves its preceding blank line plus
    # the file-final newline; chained blocks leave double blank runs. The
    # corpus has zero triple-newlines natively (verified 2026-11-28 over all
    # 10,134 files), so collapsing is safe and junction-local in effect.
    new_src = re.sub(r"\n{3,}", "\n\n", new_src)
    if new_src.endswith("\n\n"):
        new_src = new_src[:-1]

    return new_src, resolutions


# ---------------------------------------------------------------------------
# corpus dry-run (brief step 5) — in-memory, zero writes
# ---------------------------------------------------------------------------

def iter_tree_gml(gml_dir):
    """Yield (file_id, text) for every .gml file under gml_dir.

    Reads files directly. NOTE: on this host large-scale corpus scans are
    probabilistically SIGKILLed by external memory pressure (see the
    weather-proofing note at _dry_run_worker_main) — library callers get no
    protection beyond a retry of their own; the CLI retries internally."""
    for name in sorted(os.listdir(gml_dir)):
        if not name.endswith(".gml"):
            continue
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            data = f.read()
        yield name, data.decode("utf-8", errors="replace")


def dry_run(gml_dir, out=None):
    """Transform every corpus file in memory. Returns the report dict and
    prints it. Zero writes — the apply pass is task 2."""
    import sys
    out = out if out is not None else sys.stdout
    reset_synthesized()
    total_files = 0
    transformed_files = 0
    total_subs = 0
    per_rule = {}
    residual_decl_files = []
    residual_token_files = []
    stripped_blocks = 0

    for file_id, text in iter_tree_gml(gml_dir):
        total_files += 1
        new_text, resolutions = canonicalize_enums(text, file_id)
        if new_text != text:
            transformed_files += 1
        for r in resolutions:
            if r.rule == "decl-strip":
                stripped_blocks += 1
                continue
            total_subs += 1
            per_rule[r.rule] = per_rule.get(r.rule, 0) + 1
        if re.search(r"\benum\s+UnknownEnum\b", new_text):
            residual_decl_files.append(file_id)
        if re.search(r"UnknownEnum\.Value_\d+", new_text):
            residual_token_files.append(file_id)

    distinct_unknowns = sorted(_SYNTHESIZED)
    block = write_canonical_decls()

    print("=" * 64, file=out)
    print("ENUM CANONICALIZATION — CORPUS DRY-RUN (in-memory, zero writes)", file=out)
    print("=" * 64, file=out)
    print("files scanned:                    %d" % total_files, file=out)
    print("files transformed:                %d" % transformed_files, file=out)
    print("enum declaration blocks stripped: %d" % stripped_blocks, file=out)
    print("member substitutions total:       %d" % total_subs, file=out)
    print("substitutions per rule:", file=out)
    for rule in sorted(per_rule):
        print("  %-28s %d" % (rule, per_rule[rule]), file=out)
    print("distinct unknowns synthesized:    %d  %s"
          % (len(distinct_unknowns), distinct_unknowns), file=out)
    print("files with residual UnknownEnum:  %d" % len(residual_token_files), file=out)
    if residual_token_files:
        for f in residual_token_files[:20]:
            print("  RESIDUAL: " + f, file=out)
    print("files with residual enum UnknownEnum decl: %d" % len(residual_decl_files), file=out)
    if residual_decl_files:
        for f in residual_decl_files[:20]:
            print("  RESIDUAL-DECL: " + f, file=out)
    verdict = "PASS" if not residual_token_files and not residual_decl_files else "FAIL"
    print("zero-UnknownEnum verdict:         %s" % verdict, file=out)
    print("canonical decl block bytes:       %d" % len(block), file=out)

    return {
        "files": total_files,
        "transformed": transformed_files,
        "stripped_blocks": stripped_blocks,
        "substitutions": total_subs,
        "per_rule": dict(per_rule),
        "distinct_unknowns": distinct_unknowns,
        "residual_token_files": residual_token_files,
        "residual_decl_files": residual_decl_files,
        "decl_block": block,
    }


# Weather-proofing note (2026-11-28): on this host, bulk corpus scans are
# probabilistically SIGKILLed by external memory pressure (macOS jetsam
# reaps fresh small processes first; kills hit at inconsistent file counts,
# independent of read pattern — direct opens, tar streaming, and piped
# consumption all die or survive together per time window). The scan takes
# about a second, so main() runs it in a worker subprocess and retries: the
# parent performs no bulk reads, survives, and respawns the worker.

def _dry_run_worker_main(gml_dir):
    report = dry_run(gml_dir)
    return 0 if not report["residual_token_files"] and not report["residual_decl_files"] else 1

def main():
    import subprocess
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="transform every tree/gml file in memory and print the report")
    ap.add_argument("--dry-run-worker", action="store_true",
                    help="internal: run the scan in-process (parent retries on kill)")
    ap.add_argument("--attempts", type=int, default=4,
                    help="worker attempts before giving up (weather-proofing)")
    ap.add_argument("--gml", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "tree", "gml"))
    args = ap.parse_args()
    if args.dry_run_worker:
        return _dry_run_worker_main(args.gml)
    if args.dry_run:
        for attempt in range(1, max(1, args.attempts) + 1):
            rc = subprocess.call(
                [sys.executable, os.path.abspath(__file__), "--dry-run-worker",
                 "--gml", args.gml])
            if rc >= 0:
                if attempt > 1:
                    print("(scan succeeded on attempt %d)" % attempt)
                return rc
            print("(scan worker killed, rc=%d — retrying, attempt %d/%d)"
                  % (rc, attempt, args.attempts), file=sys.stderr)
        print("scan worker killed on every attempt — rerun later "
              "(external memory pressure)", file=sys.stderr)
        return 2
    ap.error("nothing to do — pass --dry-run")


if __name__ == "__main__":
    sys.exit(main())
