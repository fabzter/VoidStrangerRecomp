#!/usr/bin/env python3
"""Task 6 enrichment test — names + enums, reversible.

Verifies the enrichment pass (tools/treebuilder/enrich.py) against a scratch
tree copy. The pass rewrites tree/gml/ in place:

  1. UnknownEnum.Value_N member accesses in context-unambiguous positions are
     renamed to confidence-rated enum members per docs/enum-analysis.md §4
     (player_state, enemy_state, object_state, npc_state, menu_element), and a
     real GML enum declaration is emitted per domain in every file that uses it.
  2. Numeric asset references in typed positions (audio_play_sound(<num>,…)
     first arg, instance_create_depth/layer obj arg, draw_sprite* first arg,
     sprite_index/mask_index/object_index builtins, and plain variables whose
     uses in their object family are exclusively asset-typed) become asset
     names per decompiled/metadata/asset_indices.json.
  3. Every substitution is logged in tree/gml/_enrichment.json; reverse-enrich
     reproduces the exact pre-enrichment bytes (Ledger Ruling 2).

Checks:
  (a) obj_player events: the HIT state constant (Value_6) appears as
      pstate.hit; PSTATE_FREE appears as pstate.free — per the brief's sample
      assertion "state constant 6 appears as named enum member per
      enum-analysis table".
  (b) pushables: obj_token_push state-10 comparison appears as ostate.pushed;
      enemy files use estate.*; npc uses nstate.*.
  (c) obj_boulder_Create_0: `push_sfx = 107` appears as `push_sfx = snd_push`
      — the brief's sample assertion "`107` in push-sound context appears as
      snd_push".
  (d) Round-trip: reverse-enriching through _enrichment.json reproduces the
      exact original (pre-enrichment) bytes for 50 sampled files AND for every
      file the pass touched — byte-identity is proven by sha256 pairs logged
      in the reverse map.
  (e) Hardlink safety: no tree file the pass wrote shares an inode with
      decompiled/ afterwards (st_nlink == 1 on the tree copy).
  (f) Conservative boundary: out-of-scope uses STAY numeric/synthetic —
      obj_player_testtest keeps UnknownEnum for its alien state machine,
      battle objects keep their e_state uses, floor objects keep their o_state
      uses, and menu page-constant payloads are not rewritten as element types.
  (g) The pass is idempotent on a second run.
  (h) Enum declarations: files that had all UnknownEnum uses classified lose
      their enum UnknownEnum block; files with leftover uses keep it.

Counts are never hardcoded: expectations derive from docs/enum-analysis.md
tables and the on-disk corpus (Ledger Ruling 1).

Exit 0 = PASS, 1 = FAIL, 2 = harness error.
Usage: python3 tools/tests/test_enrichment.py [--keep] [--scratch DIR]
"""

import json
import os
import random
import re
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TREE = os.path.join(REPO, "tree")
DECOMPILED = os.path.join(REPO, "decompiled")
ENTRIES = os.path.join(DECOMPILED, "code", "CodeEntries")
ENRICH = os.path.join(REPO, "tools", "treebuilder", "enrich.py")

sys.path.insert(0, os.path.join(REPO, "tools", "treebuilder"))


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--scratch", default=None)
    args = ap.parse_args()

    failures = []
    evidence = []

    def ok(msg):
        evidence.append(msg)

    def bad(msg):
        failures.append(msg)

    if not os.path.isfile(ENRICH):
        print(f"HARNESS ERROR: {ENRICH} does not exist — enrichment pass not implemented", file=sys.stderr)
        return 2
    try:
        import enrich
    except Exception as ex:
        print(f"HARNESS ERROR: cannot import tools/treebuilder/enrich.py: {ex}", file=sys.stderr)
        return 2

    if not os.path.isdir(TREE):
        print(f"HARNESS ERROR: tree/ missing at {TREE} — run tools/treebuilder/build.py first", file=sys.stderr)
        return 2

    # self-contamination oracle: the REAL tree must be byte-identical before and
    # after this test — the pass under test runs on the scratch copy only.
    import hashlib as _hl
    def _file_sha(path):
        return _hl.sha256(open(path, "rb").read()).hexdigest()
    real_tree_sha_pre = {}
    real_probe = os.path.join(TREE, "gml", "gml_Object_obj_boulder_Create_0.gml")
    if os.path.isfile(real_probe):
        real_tree_sha_pre[real_probe] = _file_sha(real_probe)

    scratch = args.scratch or tempfile.mkdtemp(prefix="enrich-test-")
    os.makedirs(scratch, exist_ok=True)
    print(f"scratch: {scratch}")

    # Scratch gml corpus: hardlinked from the PRISTINE extraction
    # (decompiled/code/CodeEntries) — NOT from tree/gml. The canonical tree is
    # permanently enriched after Task 6; the pre-enrichment baseline exists
    # only in the extraction artifacts. Hardlinks exercise exactly the
    # replace-write-or-corruption danger shape.
    test_gml = os.path.join(scratch, "gml")
    os.makedirs(test_gml, exist_ok=True)
    n_linked = 0
    for entry in os.listdir(ENTRIES):
        if not entry.endswith(".gml"):
            continue
        src = os.path.join(ENTRIES, entry)
        dst = os.path.join(test_gml, entry)
        try:
            os.link(src, dst)
        except OSError:
            shutil.copyfile(src, dst)
        n_linked += 1
    ok(f"scratch gml corpus: {n_linked} entries hardlinked/copied from the pristine extraction")

    # Pre-enrichment sha256 of every file — the byte-exactness oracle.
    import hashlib

    def sha256_bytes(b):
        return hashlib.sha256(b).hexdigest()

    pre_hashes = {}
    pre_bytes = {}
    for entry in os.listdir(test_gml):
        b = open(os.path.join(test_gml, entry), "rb").read()
        pre_hashes[entry] = sha256_bytes(b)
    # keep original bytes for the 50-file sample comparison
    rng = random.Random(20261127)
    all_entries = sorted(pre_hashes)
    sample = rng.sample(all_entries, 50)
    # force the key files into the sample: they are the sample assertions' subjects
    must_sample = [
        "gml_Object_obj_player_Step_0.gml",
        "gml_Object_obj_boulder_Create_0.gml",
        "gml_Object_obj_token_push_Step_0.gml",
    ]
    for m in must_sample:
        if m not in sample:
            sample[-1] = m
    for entry in sample:
        pre_bytes[entry] = open(os.path.join(test_gml, entry), "rb").read()

    # ------------------------------------------------------------------
    # RUN THE PASS
    # ------------------------------------------------------------------
    print("running enrichment pass ...", flush=True)
    import time
    t0 = time.time()
    result = enrich.enrich_tree(test_gml, repo_root=REPO)
    print(f"  enrichment done in {time.time() - t0:.1f}s")
    if result is None or not isinstance(result, dict):
        bad("enrich.enrich_tree returned no result dict — cannot verify statistics")
        result = {}
    else:
        ok(f"enrichment pass completed: {result.get('files_touched', '?')} files touched, "
           f"{result.get('total_substitutions', '?')} substitutions")

    map_path = os.path.join(test_gml, "_enrichment.json")
    if not os.path.isfile(map_path):
        bad("_enrichment.json not written to the gml dir")
        rmap = {}
    else:
        rmap = json.load(open(map_path))
        ok("_enrichment.json written")

    def read(entry):
        return open(os.path.join(test_gml, entry), encoding="utf-8").read()

    # ------------------------------------------------------------------
    # (a) obj_player: state 6 → pstate.hit, state 0 → pstate.free
    # ------------------------------------------------------------------
    step = read("gml_Object_obj_player_Step_0.gml")
    if "pstate.hit" in step:
        ok("obj_player_Step_0: pstate.hit present (Value_6 renamed in player-state context)")
    else:
        bad("obj_player_Step_0: pstate.hit MISSING — HIT state was not renamed per enum-analysis table")
    if "pstate.free" in step:
        ok("obj_player_Step_0: pstate.free present (Value_0 renamed)")
    else:
        bad("obj_player_Step_0: pstate.free MISSING")
    if re.search(r"enum\s+pstate\b", step):
        ok("obj_player_Step_0: enum pstate declaration emitted")
    else:
        bad("obj_player_Step_0: enum pstate declaration missing")
    # the explicit value must survive: pstate.hit is 6 — verify declaration carries hit = 6
    m = re.search(r"enum\s+pstate\s*\{([^}]*)\}", step, re.S)
    if m and re.search(r"\bhit\s*=\s*6\b", m.group(1)):
        ok("enum pstate declares hit = 6 explicitly")
    elif m:
        # hit may also be positionally correct — but the table has holes, so
        # explicit assignments are required for correctness. count members.
        bad("enum pstate does not declare hit = 6 explicitly — hole values would misnumber")
    else:
        bad("enum pstate declaration body not parseable")

    # qualified writes in other files: obj_enemy_cm writes obj_player.state = hit
    cm = None
    cm_path = os.path.join(test_gml, "gml_Object_obj_enemy_cm_Step_0.gml")
    if os.path.isfile(cm_path):
        cm = read("gml_Object_obj_enemy_cm_Step_0.gml")
        if re.search(r"with \(instance_place\(x \+ e_move_x, y \+ e_move_y, obj_player\)\)\s*\n\s*\{\s*\n\s*state = pstate\.hit", cm):
            ok("obj_enemy_cm_Step_0: player HIT delivered as state = pstate.hit inside "
               "with(instance_place(..., obj_player)) — scoped player-state write renamed")
        else:
            bad("obj_enemy_cm_Step_0: expected 'state = pstate.hit' inside "
                "with(instance_place(..., obj_player)) — enemy attack state not renamed")
        if "pstate" in cm and not re.search(r"enum\s+pstate\b", cm):
            bad("obj_enemy_cm_Step_0 uses pstate but does not declare enum pstate — would not compile standalone")

    # ------------------------------------------------------------------
    # (b) enemy/object/npc family enums
    # ------------------------------------------------------------------
    if cm is not None:
        if "estate.act" in cm:
            ok("obj_enemy_cm_Step_0: estate.act present (e_state renamed per enemy table)")
        else:
            bad("obj_enemy_cm_Step_0: estate.act MISSING — e_state enemy-state renaming absent")

    tp = read("gml_Object_obj_token_push_Step_0.gml")
    if re.search(r"o_state\s*==\s*ostate\.pushed\b", tp):
        ok("obj_token_push_Step_0: o_state == ostate.pushed (pushable state renamed)")
    else:
        bad("obj_token_push_Step_0: 'o_state == ostate.pushed' missing — object_state renaming absent")
    if re.search(r"enum\s+ostate\b", tp):
        ok("obj_token_push_Step_0: enum ostate declaration emitted")
    else:
        bad("obj_token_push_Step_0: enum ostate declaration missing")

    npc = read("gml_Object_obj_enemy_cr_Step_0.gml")
    if "nstate." in npc:
        ok("obj_enemy_cr_Step_0: nstate.* members present (npc family renamed)")
    else:
        bad("obj_enemy_cr_Step_0: nstate.* members missing")

    # ------------------------------------------------------------------
    # (c) push_sfx = 107 → snd_push
    # ------------------------------------------------------------------
    boulder = read("gml_Object_obj_boulder_Create_0.gml")
    if re.search(r"\bpush_sfx\s*=\s*snd_push\b", boulder):
        ok("obj_boulder_Create_0: push_sfx = snd_push — push-sound context renamed per asset_indices.json")
    else:
        bad("obj_boulder_Create_0: 'push_sfx = snd_push' MISSING — the brief's sample assertion fails")
    if re.search(r"\bpush_sfx\s*=\s*107\b", boulder):
        bad("obj_boulder_Create_0: bare 'push_sfx = 107' still present — enrichment incomplete")

    # ------------------------------------------------------------------
    # (d) round-trip: reverse-enrich restores exact original bytes
    # ------------------------------------------------------------------
    if rmap:
        files_map = rmap.get("files", {})
        rt_ok = 0
        rt_bad = []
        for entry in sample:
            cur = open(os.path.join(test_gml, entry), "rb").read()
            restored = enrich.reverse_enrich_bytes(cur, files_map.get(entry)) if entry in files_map else cur
            if restored == pre_bytes[entry]:
                rt_ok += 1
            else:
                rt_bad.append(entry)
        if rt_bad:
            bad(f"round-trip: {len(rt_bad)}/50 sampled files do NOT restore exact pre-enrichment bytes: {rt_bad[:5]}")
        else:
            ok(f"round-trip: all 50 sampled files restore exact pre-enrichment bytes through the reverse map")

        # every touched file must reverse to its pre-enrichment sha256
        all_rt_bad = []
        for entry, finfo in files_map.items():
            cur = open(os.path.join(test_gml, entry), "rb").read()
            restored = enrich.reverse_enrich_bytes(cur, finfo)
            if sha256_bytes(restored) != pre_hashes[entry]:
                all_rt_bad.append(entry)
        if all_rt_bad:
            bad(f"round-trip (full corpus): {len(all_rt_bad)} touched files fail reverse-enrichment: {all_rt_bad[:5]}")
        else:
            ok(f"round-trip (full corpus): all {len(files_map)} touched files reverse to pre-enrichment sha256")

    # ------------------------------------------------------------------
    # (e) hardlink safety: written tree files must not share inodes
    # ------------------------------------------------------------------
    link_bad = []
    for entry in os.listdir(test_gml):
        if not entry.endswith(".gml"):
            continue
        st = os.stat(os.path.join(test_gml, entry))
        if st.st_nlink > 1 and entry in (rmap.get("files", {}) or {}):
            # the file was rewritten but still hardlinked → wrote in place (corruption vector)
            link_bad.append((entry, st.st_nlink))
    if link_bad:
        bad(f"hardlink safety: {len(link_bad)} REWRITTEN files still hardlinked (in-place write corruption!): "
            f"{[e for e, _ in link_bad[:5]]}")
    else:
        ok("hardlink safety: every rewritten file broke its hardlinks (replace-write confirmed)")

    # untouched files must be byte-identical (pass must not rewrite everything blindly)
    files_map = rmap.get("files", {}) if rmap else {}
    untouched_divergent = []
    checked_untouched = 0
    for entry in all_entries:
        if entry in files_map:
            continue
        cur = open(os.path.join(test_gml, entry), "rb").read()
        checked_untouched += 1
        if sha256_bytes(cur) != pre_hashes[entry]:
            untouched_divergent.append(entry)
    if untouched_divergent:
        bad(f"{len(untouched_divergent)} files NOT in the reverse map were modified: {untouched_divergent[:5]}")
    else:
        ok(f"untouched files byte-identical: {checked_untouched} files outside the reverse map unchanged")

    # ------------------------------------------------------------------
    # (f) conservative boundary — out-of-scope uses stay synthetic
    # ------------------------------------------------------------------
    tt = read("gml_Object_obj_player_testtest_Step_0.gml")
    if "UnknownEnum" in tt and "pstate" not in tt:
        ok("obj_player_testtest: alien state machine correctly left as UnknownEnum")
    elif "pstate" in tt:
        bad("obj_player_testtest: pstate leaked into the test object — its values 2-5 are NOT the player enum")
    else:
        bad("obj_player_testtest: UnknownEnum gone entirely — over-aggressive rewriting")

    # battle objects keep e_state synthetic
    bd = read("gml_Object_obj_battle_dummy_Step_0.gml") if os.path.isfile(os.path.join(test_gml, "gml_Object_obj_battle_dummy_Step_0.gml")) else None
    if bd is not None:
        if "estate" in bd:
            bad("obj_battle_dummy: estate enum leaked into battle object — alien e_state family must stay synthetic")
        else:
            ok("obj_battle_dummy: battle state machine correctly left synthetic")

    # floor objects keep o_state synthetic
    gf = read("gml_Object_obj_glassfloor_Step_0.gml")
    if "ostate" in gf:
        bad("obj_glassfloor: ostate enum leaked into floor object — floorstate is a different family (docs §3b)")
    else:
        ok("obj_glassfloor: floor family correctly left synthetic")

    # menu: element types renamed in dispatch positions, page constants not conflated
    menu_step = read("gml_Object_obj_menu_Step_0.gml")
    if re.search(r"case\s+menutype\.run_script\s*:", menu_step):
        ok("obj_menu_Step_0: case menutype.run_script — element-type dispatch renamed")
    else:
        bad("obj_menu_Step_0: menutype.run_script case label missing — menu element enum not applied to dispatches")
    create = read("gml_Object_obj_menu_Create_0.gml")
    # the settings-transfer payload is a PAGE constant (Value_2 → audio page). It
    # must NOT be renamed menutype.slider (same int, wrong domain).
    if re.search(r'UnknownEnum\.Value_1,\s*menutype\.slider', create):
        bad("obj_menu_Create_0: page-transfer payload conflated into menutype.slider — "
            "the §2 collapsed-domain warning was violated")
    else:
        ok("obj_menu_Create_0: page-transfer payloads not conflated with element types")

    # ------------------------------------------------------------------
    # (g) idempotency: second run is a no-op
    # ------------------------------------------------------------------
    print("running second enrichment pass (idempotency) ...", flush=True)
    first_run_map = json.load(open(map_path)).get("files", {}) if os.path.isfile(map_path) else {}
    map_bytes_pre = open(map_path, "rb").read() if os.path.isfile(map_path) else None
    result2 = enrich.enrich_tree(test_gml, repo_root=REPO)
    post2_divergent = 0
    for entry in sample:
        cur = open(os.path.join(test_gml, entry), "rb").read()
        # after the second run files must still reverse to the SAME originals
        # through the FIRST run's map — which must itself be preserved
        finfo = first_run_map.get(entry)
        restored = enrich.reverse_enrich_bytes(cur, finfo) if finfo else cur
        if restored != pre_bytes[entry]:
            post2_divergent += 1
    if map_bytes_pre is not None and os.path.isfile(map_path):
        if open(map_path, "rb").read() == map_bytes_pre:
            ok("idempotency: reverse map preserved byte-identically across the second pass")
        else:
            bad("idempotency: reverse map changed on the second pass — provenance chain broken")
    if result2 and result2.get("total_substitutions", 0) == 0:
        ok("idempotency: second enrichment pass performs zero substitutions")
    elif result2:
        bad(f"idempotency: second pass performed {result2.get('total_substitutions')} substitutions — pass not stable")
    if post2_divergent:
        bad(f"idempotency: {post2_divergent} sampled files no longer reverse to originals after second pass")

    # ------------------------------------------------------------------
    # (h) declaration hygiene
    # ------------------------------------------------------------------
    tp_all_classified = not re.search(r"UnknownEnum\.Value_\d+", tp)
    if tp_all_classified:
        if "enum UnknownEnum" in tp:
            bad("obj_token_push_Step_0: all uses classified but enum UnknownEnum declaration retained — dead declaration")
        else:
            ok("obj_token_push_Step_0: dead enum UnknownEnum declaration dropped after full classification")
    # a partially-classified file keeps its UnknownEnum declaration
    menu_decl_ok = ("enum UnknownEnum" in menu_step)
    if menu_decl_ok:
        ok("obj_menu_Step_0: partially-classified file retains enum UnknownEnum (page constants etc. still legal)")
    else:
        # only a failure if UnknownEnum uses remain
        if re.search(r"UnknownEnum\.Value_\d+", menu_step):
            bad("obj_menu_Step_0: UnknownEnum.Value uses remain but the declaration was dropped — would not compile")

    # ------------------------------------------------------------------
    # (i) in-process double-run correctness (review fix-round finding 1):
    # two independent corpora enriched in ONE process — one with
    # obj_menu_Create_0 padded to shift every offset. Both must classify
    # identically (types renamed, payloads synthetic); the padded file's
    # enriched content must be exactly pad + the plain enriched content.
    # Any cross-run state leakage (caches keyed by object identity) breaks
    # one of these deterministically.
    # ------------------------------------------------------------------
    pad = b"// offset-shift padding for the double-run correctness probe\n"
    dbl = {}
    for tag, use_pad in (("plain", False), ("padded", True)):
        gdir = os.path.join(scratch, "dblrun-" + tag, "gml")
        os.makedirs(gdir, exist_ok=True)
        for entry in os.listdir(ENTRIES):
            if not entry.endswith(".gml"):
                continue
            s = os.path.join(ENTRIES, entry)
            d = os.path.join(gdir, entry)
            try:
                os.link(s, d)
            except OSError:
                shutil.copyfile(s, d)
        if use_pad:
            cpath = os.path.join(gdir, "gml_Object_obj_menu_Create_0.gml")
            origb = open(cpath, "rb").read()
            os.remove(cpath)  # replace-write — hardlink safety
            with open(cpath, "wb") as fh:
                fh.write(pad + origb)
        enrich.enrich_tree(gdir, repo_root=REPO)
        dbl[tag] = open(os.path.join(gdir, "gml_Object_obj_menu_Create_0.gml"), "rb").read()

    plain_txt = dbl["plain"].decode("utf-8")
    if "menutype.run_script" in plain_txt and "menutype.transfer, UnknownEnum.Value_2" in plain_txt:
        ok("double-run plain: types renamed, page payloads synthetic in obj_menu_Create_0")
    else:
        bad("double-run plain: obj_menu_Create_0 classification wrong "
            f"(run_script present: {'menutype.run_script' in plain_txt}, "
            f"payload intact: {'menutype.transfer, UnknownEnum.Value_2' in plain_txt})")
    if dbl["padded"] == pad + dbl["plain"]:
        ok("double-run padded: enriched output exactly pad + plain output — "
           "classification is offset-relative, zero cross-run state leakage")
    else:
        bad("double-run padded: padded corpus enriched output diverges from "
            "pad + plain output — cross-run state leaked into classification")

    # ------------------------------------------------------------------
    # (j) crash-mid-loop persistence (review fix-round finding 2): if the
    # pass dies partway, files already rewritten MUST have their
    # substitutions recorded in _enrichment.json — provenance must never
    # depend on the loop completing.
    # ------------------------------------------------------------------
    crash_gml = os.path.join(scratch, "crashrun", "gml")
    os.makedirs(crash_gml, exist_ok=True)
    crash_files = [
        "gml_Object_obj_boulder_Create_0.gml",
        "gml_Object_obj_enemy_cm_Step_0.gml",
        "gml_Object_obj_menu_Step_0.gml",
        "gml_Object_obj_token_push_Step_0.gml",
    ]
    crash_pre = {}
    for entry in crash_files:
        s = os.path.join(ENTRIES, entry)
        d = os.path.join(crash_gml, entry)
        try:
            os.link(s, d)
        except OSError:
            shutil.copyfile(s, d)
        crash_pre[entry] = open(d, "rb").read()

    orig_enrich_file = enrich.enrich_file
    call_count = {"n": 0}

    def exploding_enrich_file(*a, **k):
        call_count["n"] += 1
        if call_count["n"] >= 3:
            raise RuntimeError("simulated mid-loop crash (test)")
        return orig_enrich_file(*a, **k)

    enrich.enrich_file = exploding_enrich_file
    crash_raised = False
    try:
        enrich.enrich_tree(crash_gml, repo_root=REPO)
    except RuntimeError:
        crash_raised = True
    finally:
        enrich.enrich_file = orig_enrich_file

    if not crash_raised:
        bad("crash-simulation: enrich_tree did not propagate the mid-loop crash — test harness broken")
    crash_map_path = os.path.join(crash_gml, "_enrichment.json")
    if os.path.isfile(crash_map_path):
        crash_map = json.load(open(crash_map_path)).get("files", {})
        written = [e for e in crash_files
                   if open(os.path.join(crash_gml, e), "rb").read() != crash_pre[e]]
        unrecorded = [e for e in written if e not in crash_map]
        if unrecorded:
            bad(f"crash-persistence: {len(unrecorded)} files rewritten before the crash have NO "
                f"reverse-map entries — provenance broken on abort: {unrecorded}")
        else:
            # and they must reverse byte-exactly
            rt_bad = []
            for e in written:
                cur = open(os.path.join(crash_gml, e), "rb").read()
                try:
                    restored = enrich.reverse_enrich_bytes(cur, crash_map[e])
                except Exception:
                    rt_bad.append(e)
                    continue
                if restored != crash_pre[e]:
                    rt_bad.append(e)
            if rt_bad:
                bad(f"crash-persistence: post-crash reverse-enrichment fails for {rt_bad}")
            else:
                ok(f"crash-persistence: map persisted on mid-loop abort; all {len(written)} "
                   "pre-crash rewrites recorded and reverse byte-exact")
    else:
        bad("crash-persistence: _enrichment.json missing after mid-loop crash — "
            "provenance of pre-crash rewrites lost")

    # ------------------------------------------------------------------
    # (k) re-anchoring must FAIL LOUD (review fix-round finding 3): a re-run
    # that computes NEW substitutions for a file already carrying reverse-map
    # entries must refuse loudly — silently overwriting the entry re-anchors
    # provenance to enriched bytes and Ruling 2 dies quietly.
    # ------------------------------------------------------------------
    reanchor_gml = os.path.join(scratch, "reanchorrun", "gml")
    os.makedirs(reanchor_gml, exist_ok=True)
    reanchor_files = [
        "gml_Object_obj_token_push_Step_0.gml",
        "gml_Object_obj_boulder_Create_0.gml",
    ]
    for entry in reanchor_files:
        s = os.path.join(ENTRIES, entry)
        d = os.path.join(reanchor_gml, entry)
        try:
            os.link(s, d)
        except OSError:
            shutil.copyfile(s, d)
    enrich.enrich_tree(reanchor_gml, repo_root=REPO)

    # hand-revert one substitution in token_push: the next run would compute a
    # NEW substitution for a file that already has reverse-map entries
    tp_path = os.path.join(reanchor_gml, "gml_Object_obj_token_push_Step_0.gml")
    tp_cur = open(tp_path, "rb").read()
    assert b"ostate.pushed" in tp_cur
    tp_reverted = tp_cur.replace(b"ostate.pushed", b"UnknownEnum.Value_10", 1)
    os.remove(tp_path)  # replace-write
    with open(tp_path, "wb") as fh:
        fh.write(tp_reverted)

    reanchor_loud = False
    reanchor_msg = ""
    try:
        enrich.enrich_tree(reanchor_gml, repo_root=REPO)
    except Exception as ex:
        reanchor_loud = True
        reanchor_msg = str(ex)
    if reanchor_loud:
        if "anchor" in reanchor_msg.lower() or "reverse-map" in reanchor_msg or "rebuild" in reanchor_msg.lower():
            ok(f"re-anchoring refused loudly: {reanchor_msg[:90]}")
        else:
            bad(f"re-anchoring raised but with uninformative message: {reanchor_msg[:120]}")
        # and the file must NOT have been rewritten past the refusal:
        # token_push must still contain the hand-reverted token
        tp_now = open(tp_path, "rb").read()
        if b"UnknownEnum.Value_10" in tp_now and b"ostate.pushed" not in tp_now:
            ok("re-anchoring: refusal happened before any rewrite — file+map stay consistent")
        else:
            # the file may legitimately have OTHER rewrites? no — the refuse must
            # precede the write of this file; other files don't matter here
            bad("re-anchoring: file was rewritten despite the refusal — provenance inconsistent")
    else:
        bad("re-anchoring: re-run with pre-existing map entries silently re-anchored "
            "provenance — Ruling 2 broken (no failure raised)")

    # ------------------------------------------------------------------
    # (i) C3 regression — the build/refresh enrichment deadlock is gone.
    #
    # Scenario that deadlocked before the fix: build the tree, enrich it,
    # then refresh the tree (build.py --force). The rebuild re-hardlinks
    # PRISTINE gml but used to leave the stale _enrichment.json in place;
    # the next enrich.py run computes fresh substitutions for files the
    # stale map already covers, and the re-anchoring guard hard-refuses —
    # with a remedy message ("rebuild the tree pristine and re-enrich")
    # describing the exact sequence that just failed. Undiscoverable.
    # Fixed behavior: build.py deletes gml/_enrichment.json whenever it
    # rewrites gml pristine; the refresh-then-re-enrich cycle must run
    # clean end to end.
    # ------------------------------------------------------------------
    import subprocess as _sp
    build_py = os.path.join(REPO, "tools", "treebuilder", "build.py")
    c3_tree = os.path.join(scratch, "c3-tree")
    probe_entry = "gml_Object_obj_player_Step_0.gml"

    c3b1 = _sp.run([sys.executable, build_py, "--tree", c3_tree], capture_output=True, text=True, timeout=300)
    if c3b1.returncode != 0:
        bad(f"C3: initial scratch build failed: {c3b1.stderr[-200:]}")
    else:
        c3_gml = os.path.join(c3_tree, "gml")
        # enrich round 1 — produces a real map covering real files
        c3e1 = _sp.run([sys.executable, ENRICH, "--gml", c3_gml], capture_output=True, text=True, timeout=600)
        if c3e1.returncode != 0:
            bad(f"C3: round-1 enrichment failed: {c3e1.stderr[-200:]}")
        else:
            ok("C3: round-1 enrichment of the scratch tree completed")
        if not os.path.isfile(os.path.join(c3_gml, "_enrichment.json")):
            bad("C3: round-1 enrichment wrote no _enrichment.json — scenario premise broken")
        pre_refresh_enriched = open(os.path.join(c3_gml, probe_entry), "rb").read()
        pristine_probe = open(os.path.join(ENTRIES, probe_entry), "rb").read()
        if pre_refresh_enriched == pristine_probe:
            bad("C3: probe file byte-identical after enrichment — enrichment did nothing, premise broken")

        # the refresh — this is where the stale map used to survive
        c3b2 = _sp.run([sys.executable, build_py, "--tree", c3_tree, "--force"], capture_output=True, text=True, timeout=300)
        if c3b2.returncode != 0:
            bad(f"C3: --force rebuild failed: {c3b2.stderr[-200:]}")
        else:
            if os.path.isfile(os.path.join(c3_gml, "_enrichment.json")):
                bad("C3 REGRESSION: _enrichment.json SURVIVED build.py --force — the stale map "
                    "deadlocks the next enrichment (re-anchoring refusal on freshly computed subs)")
            else:
                ok("C3: build.py --force removed the stale _enrichment.json")
            refreshed = open(os.path.join(c3_gml, probe_entry), "rb").read()
            if refreshed == pristine_probe:
                ok("C3: gml rewritten pristine by the refresh (probe byte-identical to extraction)")
            else:
                bad("C3: probe file NOT pristine after --force refresh — scenario premise broken")

            # enrich round 2 — MUST NOT deadlock. Before the fix this hard-refused
            # with the re-anchoring error; the deadlock cycle is the bug.
            c3e2 = _sp.run([sys.executable, ENRICH, "--gml", c3_gml], capture_output=True, text=True, timeout=600)
            if c3e2.returncode != 0:
                bad(f"C3 REGRESSION: re-enrichment after tree refresh FAILED — the deadlock persists: "
                    f"{(c3e2.stderr or c3e2.stdout)[-250:]}")
            elif "anchor" in (c3e2.stderr + c3e2.stdout).lower() and "refused" in (c3e2.stderr + c3e2.stdout).lower():
                bad("C3 REGRESSION: re-enrichment hit the re-anchoring refusal — the deadlock persists")
            else:
                ok("C3: re-enrichment after tree refresh succeeds — no deadlock")
                re_enriched = open(os.path.join(c3_gml, probe_entry), "rb").read()
                if b"pstate.hit" in re_enriched:
                    ok("C3: re-enrichment reproduced the enrichment (pstate.hit present in obj_player_Step_0)")
                else:
                    bad("C3: re-enrichment ran but pstate.hit missing in obj_player_Step_0 — output incomplete")
                if os.path.isfile(os.path.join(c3_gml, "_enrichment.json")):
                    ok("C3: fresh _enrichment.json written by the re-enrichment")
                else:
                    bad("C3: no _enrichment.json after re-enrichment — provenance missing")

    # ------------------------------------------------------------------
    # self-contamination check: the REAL tree must be byte-identical now
    # ------------------------------------------------------------------
    for probe, sha in real_tree_sha_pre.items():
        if os.path.isfile(probe) and _file_sha(probe) == sha:
            ok("real tree/gml byte-identical before/after the test — no self-contamination")
        else:
            bad("real tree/gml changed during the test — the test contaminated the real tree!")

    # ------------------------------------------------------------------
    verdict = "PASS" if not failures else "FAIL"
    result_doc = {
        "verdict": verdict,
        "evidence": evidence,
        "failures": failures,
        "stats": result,
    }
    out_path = os.path.join(scratch, "enrichment-test-result.json")
    with open(out_path, "w") as f:
        json.dump(result_doc, f, indent=2)

    print(f"\n=== VERDICT: {verdict} ===")
    for e in evidence:
        print(f"  + {e}")
    for x in failures:
        print(f"  - {x}")
    print(f"result json: {out_path}")
    if not args.keep and verdict == "PASS" and not args.scratch:
        shutil.rmtree(scratch, ignore_errors=True)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
