#!/usr/bin/env python3
"""Task 6 enrichment pass — semantic readability layer for tree/gml/.

Rewrites tree/gml/ in place (atomic replace-write — NEVER truncate-in-place:
tree files hardlink decompiled/, in-place mutation corrupts extraction
provenance invisibly):

  1. UnknownEnum.Value_N member accesses in context-unambiguous positions are
     renamed to confidence-rated enum members per docs/enum-analysis.md §4:
       player_state (pstate.*)  — obj_player family, qualified obj_player.state,
                                  with(obj_player*) blocks
       enemy_state  (estate.*)  — e_state everywhere except battle/test objects
       object_state (ostate.*)  — o_state everywhere except floor objects
       npc_state    (nstate.*)  — n_state everywhere except obj_dream_battle
       menu_element (menutype.*)— obj_menu element-type dispatch positions only
     A real per-file GML enum declaration is emitted for each domain a file
     uses (explicit values — the tables have holes). enum UnknownEnum is
     dropped when all of a file's uses are classified, kept otherwise.
  2. Numeric asset references in typed positions become asset names per
     decompiled/metadata/asset_indices.json: direct typed positions
     (audio_play_sound(<num>,…), instance_create_depth/layer obj arg,
     draw_sprite*(<num>,…), sprite_index/mask_index/object_index builtins)
     plus plain variables whose uses within their object family are
     exclusively asset-typed (e.g. push_sfx = 107 → snd_push).
  3. Every substitution is logged in tree/gml/_enrichment.json as spans over
     the FINAL text; reverse_enrich_bytes() splices originals back and
     reproduces the exact pre-enrichment bytes (Ledger Ruling 2).

Semantics are NEVER changed: every renamed enum member or asset name compiles
to exactly the integer it replaces (enum tables carry explicit values; asset
orders are pinned in project.json). The worst possible misclassification is a
cosmetically wrong NAME — compile-verified by the rebuild gate.

Usage:
  python3 tools/treebuilder/enrich.py [--gml DIR] [--dry-run]

  As a library: enrich_tree(gml_dir, repo_root=...) -> stats dict
                reverse_enrich_bytes(final_bytes, file_info) -> original bytes
"""

import argparse
import hashlib
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DECOMPILED = os.path.join(REPO, "decompiled")

# ---------------------------------------------------------------------------
# Confidence-rated enum tables — docs/enum-analysis.md §4, verbatim.
# Members rated ★★☆☆☆ or lower are EXCLUDED (ostate.gone ★★☆☆☆ is the only
# exclusion: letter/door family local, possibly not shared).
# ---------------------------------------------------------------------------

ENUM_TABLES = {
    "pstate": {
        0: "free", 1: "sword", 6: "hit", 7: "pushstun", 8: "falling",
        9: "enter", 10: "turnend", 11: "moveattempt", 12: "bouldertalk",
        13: "attackstart", 14: "attackrecover", 15: "dying", 16: "nocontrol",
        17: "frozen", 18: "chest", 19: "talk", 20: "stunned", 21: "sleep",
        22: "itemget", 23: "stumble", 25: "petrified", 26: "itemgetlocust",
        27: "levcheck",
    },
    "estate": {
        0: "idle", 6: "act", 9: "attackcooldown", 11: "dying", 12: "falling",
        14: "cyclestart", 15: "skip", 17: "pushing",
    },
    "ostate": {
        0: "idle", 5: "falling", 9: "shaking", 10: "pushed",
    },
    "nstate": {
        0: "idle", 1: "moving", 2: "act", 3: "hit", 4: "falling", 7: "gone",
    },
    "menutype": {
        0: "run_script", 1: "transfer", 2: "slider", 3: "cycler", 4: "toggle",
        5: "keybind", 6: "locked", 7: "special", 8: "padbind",
    },
}

# Family exclusion lists (object names — apply to all event files of the object):
# battle objects run their OWN state machines on e_state/n_state-shaped vars;
# obj_player_testtest uses values 2-5 that are provably absent from the player
# enum (docs §1). Floor objects use o_state with floorstate semantics
# (docs §3b: 0/6/7/8/14 — a separate enum the analysis did not rate).
ESTATE_EXCLUDE_OBJECTS = {
    "obj_battle_dreamXI", "obj_battle_dummy", "obj_battle_lev",
    "obj_dreamIII_battle", "obj_dream_battle", "obj_enemy_5",
    "obj_player_testtest",
}
OSTATE_EXCLUDE_OBJECTS = {
    "obj_glassfloor", "obj_bombfloor", "obj_explofloor",
}
NSTATE_EXCLUDE_OBJECTS = {
    "obj_dream_battle",  # prin_state-shaped battle machine, not the npc family
}
# bare `state` is the player state ONLY in the documented player family
# (docs §1 cross-file consistency: intro/add reuse the same numeric meanings).
PLAYER_FAMILY_OBJECTS = {"obj_player", "obj_player_intro", "obj_player_add"}

# GlobalScripts whose bare `state` reads/writes are the player's state: the
# scripts execute in their caller's scope and docs/enum-analysis.md cites each
# as player-state evidence (scr_lev_check: PSTATE_LEVCHECK/PUSHSTUN/STUNNED;
# scr_can_enemy_act: "plus player not in state 27"; scr_knocks_cancelled gates
# on the pushstun recovery). Caller-scope is unprovable lexically, so this is
# an evidence-cited allowlist, not a general rule — all other scripts keep
# bare state synthetic.
PLAYER_STATE_SCRIPT_FILES = {
    "gml_GlobalScript_scr_lev_check.gml",
    "gml_GlobalScript_scr_can_enemy_act.gml",
    "gml_GlobalScript_scr_knocks_cancelled.gml",
}

# obj_menu files in which element-type dispatch positions are classified.
MENU_DISPATCH_FILES = {
    "gml_Object_obj_menu_Step_0.gml",
    "gml_Object_obj_menu_Draw_0.gml",
}

# ---------------------------------------------------------------------------
# asset index tables (loaded once per run)
# ---------------------------------------------------------------------------


def load_asset_indices(repo_root):
    path = os.path.join(repo_root, "decompiled", "metadata", "asset_indices.json")
    data = json.load(open(path))
    tables = {}
    for section, kind in (("sprites", "sprite"), ("sounds", "sound"),
                          ("objects", "object"), ("rooms", "room")):
        tables[kind] = {e["index"]: e["name"] for e in data[section]}
    return tables


# ---------------------------------------------------------------------------
# text utilities — string masking keeps offsets stable
# ---------------------------------------------------------------------------

def mask_strings(text):
    """Replace string-literal CONTENTS with spaces, preserving length and
    offsets. The quote characters are kept. Comments are untouched because
    none exist in the corpus (verified 2026-11-27); line/block comments are
    masked too for safety."""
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
            # mask contents but keep the quotes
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


# ---------------------------------------------------------------------------
# with-scope tracking
# ---------------------------------------------------------------------------

def find_with_regions(masked):
    """Return list of (start, end, target_expr) for every with-statement body.
    Bodies are braced blocks or single statements. Nested withs produce nested
    regions; classification uses the innermost."""
    regions = []
    for m in re.finditer(r"\bwith\s*\(", masked):
        # extract target expression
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
            # single statement: scan to ';' at depth 0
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


# ---------------------------------------------------------------------------
# object family of a gml file
# ---------------------------------------------------------------------------

OBJ_FILE_RE = re.compile(
    r"gml_Object_(obj_[A-Za-z0-9_]+?)_(?:Create|Step|Draw|Alarm|Other|Destroy|Collision|"
    r"KeyPress|KeyRelease|CleanUp|RoomStart|RoomEnd|Gesture|Async|PreCreate|Broadcast)")

def object_family(filename):
    m = OBJ_FILE_RE.match(filename)
    return m.group(1) if m else None


def scan_call_args(masked, call_start):
    """Depth-aware top-level argument spans of the call starting at
    masked[call_start] (the identifier's start). Returns [(s,e), ...] of
    each argument including surrounding whitespace, or None if no '('."""
    try:
        i = masked.index("(", call_start)
    except ValueError:
        return None
    if i > call_start + 40:
        return None
    args = []
    depth = 1
    cur = i + 1
    j = i + 1
    while j < len(masked):
        ch = masked[j]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                args.append((cur, j))
                return args
        elif ch == "," and depth == 1:
            args.append((cur, j))
            cur = j + 1
        j += 1
    return None


# ---------------------------------------------------------------------------
# classification — enum member rewrites
# ---------------------------------------------------------------------------

STATE_WORD = r"(?:\w+\.)?state"
ESTATE_WORD = r"(?:\w+\.)?e_state"
OSTATE_WORD = r"(?:\w+\.)?o_state"
NSTATE_WORD = r"(?:\w+\.)?n_state"

QUAL_PLAYER_STATE_RE = re.compile(r"obj_player(?:_intro|_add)?\.state")


def classify_use(masked, mstart, mend, filename, with_regions, pos2_spans=()):
    """Classify one UnknownEnum.Value_N use. Returns (domain, why) or (None, why)."""
    line_start = masked.rfind("\n", 0, mstart) + 1
    line_end = masked.find("\n", mend)
    if line_end == -1:
        line_end = len(masked)
    before = masked[line_start:mstart]
    after = masked[mend:line_end]

    # ---- case labels in obj_menu Step/Draw: element-type dispatch ----
    if filename in MENU_DISPATCH_FILES and re.search(r"\bcase\s*$", before):
        return "menutype", "menu element-type dispatch case label"

    # ---- ds_grid col-1 comparisons in obj_menu Step/Draw ----
    if filename in MENU_DISPATCH_FILES:
        if re.search(r"ds_grid_get\s*\(\s*\w+\s*,\s*1\s*,.+\)\s*(?:==|!=|<=|>=|<|>)\s*$", before):
            return "menutype", "menu column-1 element-type comparison"

    # ---- ds_grid_set(_, 1, _, UnknownEnum) in obj_menu files / scr_loadmenu ----
    if filename.startswith("gml_Object_obj_menu_") or filename == "gml_GlobalScript_scr_loadmenu.gml":
        if re.search(r"ds_grid_set\s*\(\s*\w+\s*,\s*1\s*,\s*[^,]+,\s*$", before):
            return "menutype", "menu column-1 element-type write"

    # ---- create_menu_page position-2 (obj_menu_Create_0 only) ----
    if filename == "gml_Object_obj_menu_Create_0.gml":
        if pos2_spans and in_any_span(mstart, pos2_spans):
            return "menutype", "create_menu_page element-type position"

    # ---- qualified player state ----
    left_m = re.search(r"([\w.\[\]]+)\s*(==|!=|<=|>=|<|>)\s*$", before)
    right_m = re.match(r"\s*(==|!=|<=|>=|<|>)\s*([\w.\[\]]+)", after)
    assign_m = re.search(r"([\w.\[\]]+)\s*=(?![=<>])\s*$", before)

    operand = None
    direction = None
    if left_m:
        operand, direction = left_m.group(1), "left"
    elif right_m:
        operand, direction = right_m.group(2), "right"
    elif assign_m:
        operand, direction = assign_m.group(1), "assign-left"

    if operand is not None:
        op = re.sub(r"\[[^\]]*\]", "", operand)  # strip array indexing
        if QUAL_PLAYER_STATE_RE.fullmatch(op):
            return "pstate", "qualified obj_player.state access"
        if re.fullmatch(ESTATE_WORD, op):
            obj = object_family(filename)
            if obj in ESTATE_EXCLUDE_OBJECTS:
                return None, f"e_state in excluded object {obj} (alien state machine)"
            return "estate", "e_state enemy-state access"
        if re.fullmatch(OSTATE_WORD, op):
            obj = object_family(filename)
            if obj in OSTATE_EXCLUDE_OBJECTS:
                return None, f"o_state in excluded floor object {obj}"
            return "ostate", "o_state pushable-state access"
        if re.fullmatch(NSTATE_WORD, op):
            obj = object_family(filename)
            if obj in NSTATE_EXCLUDE_OBJECTS:
                return None, f"n_state in excluded object {obj}"
            return "nstate", "n_state npc-state access"
        if re.fullmatch(r"state", op):
            # bare state: player-family file, or inside a with() whose target
            # is the player — directly (with(obj_player)) or through an
            # instance lookup of obj_player (with(instance_place(…, obj_player))).
            obj = object_family(filename)
            wtarget = innermost_with(with_regions, mstart)
            if wtarget:
                wt = wtarget.strip()
                if re.fullmatch(r"obj_player(?:_intro|_add)?", wt):
                    return "pstate", "bare state inside with(obj_player*)"
                if re.fullmatch(r"instance_(?:place|position)\s*\(.*obj_player(?:_intro|_add)?\s*\)\s*", wt):
                    return "pstate", "bare state inside with(instance_place(…, obj_player))"
                return None, f"bare state inside with({wtarget}) — not player-family"
            if obj in PLAYER_FAMILY_OBJECTS:
                return "pstate", f"bare state in player-family object {obj}"
            if filename in PLAYER_STATE_SCRIPT_FILES:
                return "pstate", f"bare state in player-state script {filename} (docs-cited)"
            return None, "bare state outside player family — alien state machine"
        # qualified bare .state on non-player object: alien
        if re.fullmatch(r"\w+\.state", op):
            return None, "qualified .state of non-player object"
    return None, "no unambiguous state-shaped operand context"


def menu_position2_spans(masked):
    """Spans (start,end) of position-2 (element-type) elements inside the row
    arrays of create_menu_page(...) calls. Computed over the pre-edit masked
    text. NOT cached — caching by id() is a use-after-free hazard across
    in-process runs (review finding: freed string addresses get reused, stale
    spans computed against different text misclassify menu payloads)."""
    spans = []
    for m in re.finditer(r"\bcreate_menu_page\s*\(", masked):
        i = masked.index("(", m.start())
        # scan inside the call: depth relative to the call paren
        depth = 1
        j = i + 1
        while j < len(masked) and depth >= 1:
            ch = masked[j]
            if ch == "[":
                # a row array: parse elements, take element index 1 (the type)
                elems = parse_array_elements(masked, j)
                close = matching_bracket(masked, j)
                if len(elems) >= 2:
                    spans.append(elems[1])
                j = (close + 1) if close is not None else (j + 1)
                continue
            if ch in "({":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "}":
                depth -= 1
            j += 1
    return spans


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
    at masked[start] == '['. Returns [(start,end), ...] with spans covering
    the stripped element text."""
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


# ---------------------------------------------------------------------------
# asset renaming — direct typed positions + variable flow
# ---------------------------------------------------------------------------

DIRECT_POSITIONS = [
    # (kind, regex on masked text; capture group 1 = the numeric literal)
    ("sound", re.compile(r"\baudio_play_sound\(\s*(\d+)\s*,")),
    ("sound", re.compile(r"\baudio_stop_sound\(\s*(\d+)\s*[,\)]")),
    ("sprite", re.compile(r"\bdraw_sprite(?:_ext|_part|_stretched|_general|_tiled)?\(\s*(\d+)\s*,")),
    ("sprite", re.compile(r"(?<![\w.\]])sprite_index\s*=\s*(\d+)\s*;")),
    ("sprite", re.compile(r"(?<![\w.\]])mask_index\s*=\s*(\d+)\s*;")),
    ("object", re.compile(r"(?<![\w.\]])object_index\s*=\s*(\d+)\s*;")),
]

SOUND_USE_POSITIONS = [
    re.compile(r"\baudio_play_sound\(\s*([A-Za-z_]\w*)\s*,"),
    re.compile(r"\baudio_stop_sound\(\s*([A-Za-z_]\w*)\s*[,\)]"),
]
SPRITE_USE_POSITIONS = [
    re.compile(r"\bdraw_sprite(?:_ext|_part|_stretched|_general|_tiled)?\(\s*([A-Za-z_]\w*)\s*,"),
    re.compile(r"(?<![\w.\]])sprite_index\s*=\s*([A-Za-z_]\w*)\s*;"),
    re.compile(r"(?<![\w.\]])mask_index\s*=\s*([A-Za-z_]\w*)\s*;"),
]
LIT_ASSIGN_RE = re.compile(r"(?<![\w.\[\]])([A-Za-z_]\w*)\s*=\s*(\d+)\s*;")
NONLIT_ASSIGN_TMPL = r"(?<![\w.\[\]]){ident}\s*=(?![=])\s*([^;\d\s][^;]*);"


def build_family_flow(gml_files_texts):
    """Per object family, per identifier: literal int assignments and typed
    uses. Returns {(obj, ident): {'sound': bool, 'sprite': bool, 'blocked': bool}}"""
    fam_idents = {}
    for obj, files in gml_files_texts.items():
        if obj is None:
            continue
        for fname, (text, masked) in files.items():
            for m in LIT_ASSIGN_RE.finditer(masked):
                ident, val = m.group(1), int(m.group(2))
                key = (obj, ident)
                info = fam_idents.setdefault(key, {"litvals": set(), "sound": False, "sprite": False, "blocked": False})
                info["litvals"].add(val)
            for pat in SOUND_USE_POSITIONS:
                for m in pat.finditer(masked):
                    key = (obj, m.group(1))
                    info = fam_idents.setdefault(key, {"litvals": set(), "sound": False, "sprite": False, "blocked": False})
                    info["sound"] = True
            for pat in SPRITE_USE_POSITIONS:
                for m in pat.finditer(masked):
                    key = (obj, m.group(1))
                    info = fam_idents.setdefault(key, {"litvals": set(), "sound": False, "sprite": False, "blocked": False})
                    info["sprite"] = True
            # non-literal assignments block the variable (handle/risky flow)
            idents_here = {m.group(1) for m in LIT_ASSIGN_RE.finditer(masked)}
            for ident in idents_here:
                nonlit = re.compile(NONLIT_ASSIGN_TMPL.format(ident=re.escape(ident)))
                for nm in nonlit.finditer(masked):
                    rhs = nm.group(1).strip()
                    # integer-arithmetic literal chains are fine (rare); any
                    # non-digit-leading rhs blocks
                    key = (obj, ident)
                    info = fam_idents.setdefault(key, {"litvals": set(), "sound": False, "sprite": False, "blocked": False})
                    info["blocked"] = True
    return fam_idents


def flow_type(fam_idents, obj, ident, tables):
    """Decide whether literal assignments to `ident` in object family `obj`
    are asset refs of one unambiguous kind. Returns 'sound'/'sprite'/None."""
    info = fam_idents.get((obj, ident))
    if not info or info["blocked"] or not info["litvals"]:
        return None
    if info["sound"] and not info["sprite"]:
        if all(v in tables["sound"] for v in info["litvals"]):
            return "sound"
    if info["sprite"] and not info["sound"]:
        if all(v in tables["sprite"] for v in info["litvals"]):
            return "sprite"
    return None


# ---------------------------------------------------------------------------
# the enrichment engine
# ---------------------------------------------------------------------------

def replace_write_bytes(path, data):
    """Atomic-ish replace-write: unlink first, then write. Mandatory for
    hardlinked tree files — open(path,'wb') truncates IN PLACE and corrupts
    decompiled/ through shared inodes (learned the hard way 2026-11-27).
    Write to temp + rename for crash atomicity."""
    dirn = os.path.dirname(path)
    tmp = os.path.join(dirn, ".enrich-tmp-" + os.path.basename(path))
    with open(tmp, "wb") as f:
        f.write(data)
    if os.path.lexists(path):
        os.remove(path)
    os.rename(tmp, path)


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def enrich_file(text, filename, tables, fam_idents, obj):
    """Enrich one file's text. Returns (new_text, subs_list, stats).
    subs entries: dicts with final-start/len/original/replacement/rule/why —
    final offsets are filled in by the caller after applying."""
    masked = mask_strings(text)
    edits = []  # (start, end_exclusive, replacement, rule, why)
    covered = []  # (start, end) occupied regions for overlap checks

    def add(start, end, repl, rule, why):
        # overlap protection: any overlap → skip the edit
        for s, e in covered:
            if start < e and end > s:
                return False
        edits.append((start, end, repl, rule, why))
        covered.append((start, end))
        return True

    # ------------------------------------------------------------------
    # Pass 1: enum member classification + declaration handling
    # ------------------------------------------------------------------
    decl = None
    for m in re.finditer(r"\benum\s+UnknownEnum\s*\{", masked):
        decl = parse_enum_decl(masked, m.start())
        break  # one per file in practice

    member_values = decl[2] if decl else {}
    with_regions = find_with_regions(masked)

    # position-2 menu spans: computed once per file (never cached across
    # files or runs) so classification always matches THIS text's offsets
    pos2_spans = menu_position2_spans(masked) if filename == "gml_Object_obj_menu_Create_0.gml" else ()

    value_uses = []
    use_pat = re.compile(r"UnknownEnum\.Value_(\d+)")
    for m in use_pat.finditer(masked):
        if decl and decl[0] <= m.start() <= decl[1]:
            continue  # inside the declaration itself (member names are bare, but be safe)
        value_uses.append((m.start(), m.end(), int(m.group(1))))

    domains_used = {}  # domain -> set of values used
    total_uses = len(value_uses)
    classified = 0
    skipped = 0

    for mstart, mend, val in value_uses:
        domain, why = classify_use(masked, mstart, mend, filename, with_regions, pos2_spans)
        if domain is None:
            skipped += 1
            continue
        table = ENUM_TABLES[domain]
        if val not in table:
            skipped += 1
            continue  # hole value or out-of-table — stays synthetic by design
        member = table[val]
        # the decompiled declaration may disagree about the value — trust the
        # member NAME's declared integer in THIS file: Value_N is literally N
        # only if the file's decl says so. UTMT decls are verified consistent
        # (docs preamble), but a mismatch means skip.
        vname = f"Value_{val}"
        if member_values.get(vname, val) != val:
            skipped += 1
            continue
        if add(mstart, mend, f"{domain}.{member}", "enum-member", why):
            classified += 1
            domains_used.setdefault(domain, set()).add(val)
        else:
            skipped += 1

    # ------------------------------------------------------------------
    # Pass 2: asset renames — direct typed positions
    # ------------------------------------------------------------------
    asset_count = 0
    for kind, pat in DIRECT_POSITIONS:
        for m in pat.finditer(masked):
            lit_start, lit_end = m.start(1), m.end(1)
            val = int(m.group(1))
            name = tables[kind].get(val)
            if name is None:
                continue
            # don't rename inside the enum declaration region (impossible, but safe)
            if decl and decl[0] <= lit_start <= decl[1]:
                continue
            if add(lit_start, lit_end, name, f"asset-{kind}-direct",
                   f"numeric literal in typed {kind} position"):
                asset_count += 1

    # instance_create_depth/layer obj argument — depth-aware arg scanning
    # (regexes cannot parse nested call args; a naive one matched nested
    # irandom_range() ints as object indices — false positives caught in review)
    for fn in ("instance_create_depth", "instance_create_layer"):
        for m in re.finditer(r"\b" + fn + r"\s*\(", masked):
            args = scan_call_args(masked, m.start())
            if args is None or len(args) < 4:
                continue
            a4s, a4e = args[3]
            seg = masked[a4s:a4e].strip()
            # offset of stripped content within the original span
            lead = len(masked[a4s:a4e]) - len(masked[a4s:a4e].lstrip())
            if re.fullmatch(r"\d+", seg):
                val = int(seg)
                name = tables["object"].get(val)
                if name is None:
                    continue
                lit_start, lit_end = a4s + lead, a4s + lead + len(seg)
                if decl and decl[0] <= lit_start <= decl[1]:
                    continue
                if add(lit_start, lit_end, name, "asset-object-direct",
                       "numeric literal in instance_create obj position"):
                    asset_count += 1

    # ------------------------------------------------------------------
    # Pass 3: asset renames — variable flow (literal assignments to
    # asset-typed variables)
    # ------------------------------------------------------------------
    if obj is not None:
        for m in LIT_ASSIGN_RE.finditer(masked):
            ident, val = m.group(1), int(m.group(2))
            kind = flow_type(fam_idents, obj, ident, tables)
            if kind is None:
                continue
            name = tables[kind].get(val)
            if name is None:
                continue
            lit_start, lit_end = m.start(2), m.end(2)
            if decl and decl[0] <= lit_start <= decl[1]:
                continue
            if add(lit_start, lit_end, name, f"asset-{kind}-flow",
                   f"literal assigned to {kind}-typed variable '{ident}'"):
                asset_count += 1

    # ------------------------------------------------------------------
    # Pass 4: enum declarations — emit domain decls, drop dead UnknownEnum
    # ------------------------------------------------------------------
    remaining_uses = total_uses - classified
    if domains_used:
        decls_text = ""
        for domain in sorted(domains_used):
            table = ENUM_TABLES[domain]
            vals = sorted(table)
            lines = [f"enum {domain}", "{"]
            for i, v in enumerate(vals):
                comma = "," if i < len(vals) - 1 else ""
                lines.append(f"    {table[v]} = {v}{comma}")
            lines.append("}")
            decls_text += "\n".join(lines) + "\n\n"
        decls_text = decls_text.rstrip("\n")
        if decl is not None:
            # insert the domain declarations at the UnknownEnum block —
            # replacing it entirely when every use was classified (the
            # synthetic declaration is dead), appending after it otherwise
            if remaining_uses == 0:
                add(decl[0], decl[1] + 1, decls_text, "enum-decl-swap",
                    "enum UnknownEnum fully classified — swapped for domain declarations")
            else:
                add(decl[1] + 1, decl[1] + 1, "\n\n" + decls_text, "enum-decl-inject",
                    "domain declarations appended after enum UnknownEnum")
        else:
            # no declaration in file (corpus-verified impossible, defensive)
            add(len(text), len(text), "\n\n" + decls_text, "enum-decl-inject",
                "domain declarations appended at end of file (no pre-existing UnknownEnum decl)")

    if not edits:
        return text, [], {"classified": 0, "skipped": skipped, "assets": 0}

    # ------------------------------------------------------------------
    # apply: reconstruct new text, computing FINAL offsets for the reverse map
    # ------------------------------------------------------------------
    edits.sort(key=lambda e: e[0])
    out = []
    subs = []
    pos = 0
    cur_out = 0
    for start, end, repl, rule, why in edits:
        out.append(text[pos:start])
        cur_out += start - pos
        final_start = cur_out
        out.append(repl)
        cur_out += len(repl)
        subs.append({
            "start": final_start,
            "len": len(repl),
            "original": text[start:end],
            "replacement": repl,
            "rule": rule,
            "why": why,
        })
        pos = end
    out.append(text[pos:])
    new_text = "".join(out)

    return new_text, subs, {"classified": classified, "skipped": skipped, "assets": asset_count}


def reverse_enrich_bytes(final_bytes, file_info):
    """Reverse one file through its reverse-map entries. splices `original`
    back over each [start, start+len) span (processed in descending order so
    offsets stay valid). file_info None or empty → passthrough."""
    if not file_info:
        return final_bytes
    text = final_bytes.decode("utf-8")
    subs = sorted(file_info.get("subs", []), key=lambda s: s["start"], reverse=True)
    for s in subs:
        start = s["start"]
        end = start + s["len"]
        if text[start:end] != s["replacement"]:
            raise ValueError(f"reverse map span mismatch at {start}: "
                             f"expected {s['replacement']!r}, found {text[start:end]!r}")
        text = text[:start] + s["original"] + text[end:]
    return text.encode("utf-8")


def enrich_tree(gml_dir, repo_root=REPO):
    """Run the full enrichment pass over gml_dir. Returns stats dict."""
    tables = load_asset_indices(repo_root)

    # load all files once (needed for cross-file family flow analysis)
    files_texts = {}  # obj -> {fname: (text, masked)}
    all_files = sorted(f for f in os.listdir(gml_dir) if f.endswith(".gml"))
    per_file = {}
    for fname in all_files:
        path = os.path.join(gml_dir, fname)
        raw = open(path, "rb").read()
        text = raw.decode("utf-8")
        per_file[fname] = (path, raw, text)

    # family grouping for flow analysis
    fam = {}
    for fname, (path, raw, text) in per_file.items():
        obj = object_family(fname)
        masked = mask_strings(text)
        fam.setdefault(obj, {})[fname] = (text, masked)
    fam_idents = build_family_flow(fam)

    # Idempotency/provenance rule: an existing reverse map is LOADED and
    # preserved — never reinitialized. A second pass over an already-enriched
    # corpus performs zero substitutions and leaves the map intact, keeping
    # byte-exact provenance anchored to the ORIGINAL pre-enrichment bytes.
    # Rewriting a fresh empty map would silently corrupt provenance.
    map_path = os.path.join(gml_dir, "_enrichment.json")
    if os.path.isfile(map_path):
        reverse_map = json.load(open(map_path))
        reverse_map.setdefault("files", {})
    else:
        reverse_map = {"version": 1, "files": {}}
    stats = {
        "files_touched": 0,
        "total_substitutions": 0,
        "enum_classified": 0,
        "enum_skipped": 0,
        "asset_renames": 0,
        "files": {},
    }

    def write_reverse_map():
        """Persist the reverse map if non-empty and changed. Factored out so
        the write loop can guarantee persistence in a finally-block: provenance
        must survive ANY mid-loop abort (review fix-round finding 2)."""
        if not reverse_map["files"]:
            return
        payload = json.dumps(reverse_map, indent=1).encode("utf-8")
        # only rewrite when content changed (idempotent second runs leave the
        # file byte-identical without touching it at all)
        if not os.path.isfile(map_path) or open(map_path, "rb").read() != payload:
            replace_write_bytes(map_path, payload)

    try:
        for fname, (path, raw, text) in per_file.items():
            obj = object_family(fname)
            new_text, subs, fstats = enrich_file(text, fname, tables, fam_idents, obj)
            if not subs:
                continue
            new_bytes = new_text.encode("utf-8")
            if new_bytes == raw:
                continue

            # Re-anchoring guard (review fix-round finding 3): a file that
            # already carries reverse-map entries must never be substituted
            # again — the new subs would be relative to ENRICHED input while
            # the map claims pre-enrichment provenance, silently re-anchoring
            # Ruling 2's chain. Composition is unsound (edit positions interact
            # across rounds), so the only correct answers are refuse or rebase.
            # We refuse loudly BEFORE touching the file, keeping file+map
            # consistent, and tell the operator how to rebase (rebuild the
            # pristine tree, then re-enrich).
            existing = reverse_map["files"].get(fname)
            if existing and existing.get("subs"):
                raise RuntimeError(
                    f"reverse-map re-anchoring refused: {fname} already carries "
                    f"{len(existing['subs'])} reverse-map entries from a prior run, and this run "
                    f"computed {len(subs)} NEW substitutions for it. Composing them is unsound. "
                    "Rebuild the tree pristine (tools/treebuilder/build.py --force) and re-enrich "
                    "in a single pass, or hand-revert the file through reverse_enrich_bytes first.")

            # Record provenance BEFORE the write: if anything below crashes,
            # the finally-block still persists a map that covers every file
            # written so far (this one included iff the write completes; a map
            # entry without a completed write fails LOUDLY on any reverse
            # attempt, never silently).
            reverse_map["files"][fname] = {
                "pre_sha256": sha256(raw),
                "subs": subs,
            }

            replace_write_bytes(path, new_bytes)
            # hardlink guard: a rewritten file MUST NOT share inodes any more
            st = os.stat(path)
            if st.st_nlink != 1:
                raise RuntimeError(f"hardlink guard: {fname} still has nlink={st.st_nlink} after rewrite — "
                                   "in-place corruption risk, aborting")
            stats["files_touched"] += 1
            stats["total_substitutions"] += len(subs)
            stats["enum_classified"] += fstats["classified"]
            stats["enum_skipped"] += fstats["skipped"]
            stats["asset_renames"] += fstats["assets"]
            stats["files"][fname] = fstats
    finally:
        # Provenance persistence is unconditional: files already rewritten when
        # any abort strikes (compile-time bugs, the hardlink guard, operator
        # interrupts) MUST have their substitutions on disk, or the written
        # files are unprovenanced mutations until the next full tree rebuild.
        write_reverse_map()

    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gml", default=os.path.join(REPO, "tree", "gml"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.dry_run:
        # dry-run against a throwaway hardlinked copy
        import shutil
        import tempfile
        scratch = tempfile.mkdtemp(prefix="enrich-dryrun-")
        for f in os.listdir(args.gml):
            if f.endswith(".gml"):
                try:
                    os.link(os.path.join(args.gml, f), os.path.join(scratch, f))
                except OSError:
                    shutil.copyfile(os.path.join(args.gml, f), os.path.join(scratch, f))
        stats = enrich_tree(scratch, repo_root=REPO)
        shutil.rmtree(scratch, ignore_errors=True)
        print(f"dry run: {stats['files_touched']} files would be touched, "
              f"{stats['total_substitutions']} substitutions "
              f"({stats['enum_classified']} enum members classified / {stats['enum_skipped']} skipped, "
              f"{stats['asset_renames']} asset renames)")
        return 0

    stats = enrich_tree(args.gml, repo_root=REPO)
    print(f"enrichment: {stats['files_touched']} files rewritten, "
          f"{stats['total_substitutions']} substitutions "
          f"({stats['enum_classified']} enum members classified / {stats['enum_skipped']} skipped, "
          f"{stats['asset_renames']} asset renames)")
    print(f"reverse map: {os.path.join(args.gml, '_enrichment.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
