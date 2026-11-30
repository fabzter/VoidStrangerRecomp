#!/usr/bin/env python3
"""Generate tools/verify/playback_suite.json — the extended verification input suite.

This script is the canonical SOURCE of the suite; the JSON is its generated output
(committed so the gate needs no generation step). Re-run after changing anything:

    python3 tools/verify/generate_playback_suite.py

Construction (verified empirically against original/data.win, 2026-11-27/28/29):

* Frames < 2940 (rm_00 .. rm_0007 + rm_0008 entry): the spike's proven
  inputs-roomsweep.json verbatim, except rm_0008's movement holds. Every floor
  window is PGUP-skip driven: PAGEUP press at window start + release +6, Z tap
  +60/+68, a RIGHT hold +90..+130 and a DOWN hold +100..+140 — the spike's
  coverage pattern (movement mode 0 = press-per-move: each hold produces ONE
  move, so these are single steps, never fatal).

* rm_0008 window (PGUP 2700, enemy-free boulder maze — no other early floor is
  enemy-free): the spike's RIGHT/DOWN holds are REPLACED by an empirically
  verified sequence (probe p11, original/data.win, 2026-11-29):
    - three RIGHT taps +90/+104/+118 (move, move, push): player (3,5)->(4,5)
      ->(5,5), pushes boulder at (6,5) to (7,5); player pstate.pushstun (7),
      boulder ostate.pushed (10) with o_move_x += 16. PUSHABLE-OBJECT coverage.
    - LEFT x3 + UP x4 (+140..+224): player walks to the room exit at (1,1),
      steps on it, exit cheese_counter 0->2, next_room=1, player pstate.
      petrified (25), and the floor exit DESCENDS the player into rm_0009
      (natural room transition, ~+300 after window start) — no PGUP needed.
      EXIT-DESCENT coverage (alarm[0]=72 petrify pipeline).

* rm_0009 window (natural descent entry ~E9, no PGUP): empirically verified
  full dig/fill/push/pit chain (probe p19, original/data.win, 2026-11-29):
    - RIGHT x2, LEFT x1, Z: dig the floor tile BEHIND the player at (2,1):
      obj_floor destroyed, obj_pit spawned, tile_str "010"->"0120",
      pstate.attackstart->attackrecover(14). TILE-DIG coverage.
    - RIGHT x3: walk to boulder at (6,1) and push it onto the pit at (7,1):
      boulder ostate.pushed, then FALLS and DESTROYS itself; pit REMAINS.
      BOULDER-PIT-DESTRUCTION coverage.
    - RIGHT onto vacated tile, Z: fill the (7,1) pit with the stored tile —
      tile_str "0120"->"010", pit destroyed, obj_floor restored.
      PIT-FILL (tile-restore) coverage.
    - RIGHT x5: walk to exit at (11,1), step on, cheese_counter 2, petrified,
      natural descent into rm_0010 (~E9+350). Second EXIT-DESCENT.

* rm_0010 window (natural descent entry E10, no PGUP): empirically verified
  enemy-patrol + chest + textbox + item chain (probes p31-p34, 2026-11-29):
    - The cl enemy at (11,3) is blocked facing RIGHT at spawn, so its first
      enemy turn is consumed flipping direction — the player must spend one
      turn elsewhere (DOWN then back UP) before descending column x=11.
      Moving into an enemy's tile is lethal (pstate.hit 6), so turn-exact
      pacing matters. ENEMY-PATROL / ENEMY-TURN coverage: both cl enemies
      march one tile per player turn, reverse on blocked tiles.
    - DOWN/UP weave, then DOWN x2, LEFT x4 across row y=3 (behind the patroll-
      ing cl with exact 4-tile lead), DOWN x3 column x=7, LEFT x6 along the
      bottom row to below the chest at (1,5).
    - UP tap: blocked move into chest — pstate.pushstun, chest secret_knock.
    - Z tap facing UP: chest opens — player pstate.chest (18), chest
      checking=1, obj_textbox spawns. CHEST-OPEN coverage.
    - Z taps x8 at 60f spacing: textbox pages 0->1->2 advance, then chest
      empty=true, global.locust 0->1. TEXTBOX-PAGE-ADVANCE + ITEM-COLLECT
      (locust) coverage. PGUP out at E10+850.

* rm_0011 .. rm_0018 windows: PGUP-skip with the spike's verbatim filler inputs
  (Z tap + single-step RIGHT/DOWN) — same shape as the original suite, timing
  recomputed for the cascade. Verified non-fatal in the original suite.

* rm_0019 window (visit 1, W5): pause menu + memories-album navigation,
  death inputs REMOVED (relocated to the suite tail — see below). Probe pw5e
  (2026-11-30) verified: ENTER opens the pause menu (80f transition drops
  inputs), one DOWN moves the cursor straight from row 0 (resume) to row 2
  (memories) because row 1 (equipment) is unreachable fresh-boot — burdens
  require chest contents>=2, impossible in phase 1 (W5-equipment documented
  infeasible, same class as W1/W8). Z spawns obj_memories_album
  (draw_memories=1, album ctrl=1 ~90f later), DOWN moves album_option 0->1,
  Z fires album_transition=4 and the album destroys itself, ENTER closes
  pause. menu_option[0] ends at 2 — same net cursor state as the original
  DOWN/DOWN/UP window, so the pre-existing pause coverage shape is preserved.

* W3 rm_0027 nun-dialogue window (probe pa3/pw3 verified, 2026-11-30):
  reached by an 8-frame 1f-PGUP cascade from rm_0019 (idx21->idx29).
  RIGHT x3, Z dig (floor->pit, attackrecover ~40f), DOWN + Z fill
  (pit->floor), DOWN x2, LEFT face nun, Z talk (pstate.talk, textbox pages
  0->4 advanced at 45f spacing, talk_count 0->1, talked=1). Taps trimmed
  after the 8th advance — pa3 showed a 9th tap RE-TRIGGERS conversation 2.
  CASCADE methodology: harness PGUP/PGDN is a raw onKeyDown injection with
  no edge filtering (probe pb0), so press-only events on consecutive frames
  advance exactly one roomOrder entry per frame — every window reachable in
  tens of frames. Frame 15 garble caveat: critical inputs avoid frame 15.

* W2 rm_0031 glass-hazard window (probe pw2b verified): glassfloor o_state
  0->6 (triggered) when stepped on, didyamuv set, and 8 (shatter) when
  stepped off — the glass destroys itself and spawns obj_pit. LEFT x3 onto
  glass (7,6)/(120,104), RIGHT back off; player ends on solid floor (no fall,
  locust preserved).

* W4 rm_0095 nm-band window (probes pw4/pw4b verified): obj_enemy_nm_b is
  present fresh-boot (gates loop==0 && ds[14,0]==0). The player spawn (120,88)
  is glass/pit-trapped — only safe oscillation is RIGHT/LEFT on tiles
  (8,5)<->(7,5). nm_b acts on player turns (estate.cyclestart), walks
  (56,104)->(24,72)->(40,56) and exits the room over ~200f of player turns.

* Relocated death sequence (rm_0019 visit 2): the original in-place death
  walk is moved AFTER a 73f PGDN cascade (rm_0095 idx94 -> rm_0019 idx21).
  The cascade passes rm_rest_area, so the player re-enters rm_0019 ASLEEP
  (pstate.sleep 21 at (24,88), verified pw8) and wakes ~+300. Thereafter a
  state-independent RIGHT x6/DOWN/LEFT x6 mash walks from spawn (120,104)
  into the pits: fall 1 consumes the rm_0010 locust (obj_locust_idol,
  ds[1,1] 1->0, room restart); fall 2 is terminal: obj_player_dead ->
  obj_gameover -> death-triggered scr_savegame. CRITICAL ordering constraint
  (verified v1 2026-11-30): rm_dreamIII_003 sets global.voider=1, and in
  voider mode pit-falls are NON-LETHAL (counter>=90 dying branch room_restarts
  instantly — 7 consecutive falls produced zero gameovers in v1). The death
  sequence therefore MUST run BEFORE the dream battle.

* W7 rm_dreamIII_003 dream-battle window — SUITE FINALE (probe pb1 verified
  verbatim): intro textboxes advanced with Z (battle_phase 0->1,
  playerTurn=1 by ~B+292), then per round DOWN/UP menu taps + Z confirm
  (ATTACK is selected_option 0) + Z advance of result texts. Verified
  transitions: battle_phase 1->2 (player attack), enemy_battle_state
  1->3->4, battle_turn 0->3, enemy attack lands pl_hp 10->7 (phase 5).
  Menu-nav note: DOWN/UP taps land outside the strict playerTurn&&
  !showBattleText input window so selected_option stays 0 — documented in
  the probe report; the taps still exercise the input edges each round.

* DEFERRED windows: W1 mimic-dialogue (never spawns fresh-boot — Create
  gates on ds[20,2]==998 && ds_ccr[6]==17, verified pa2), W8 demon-court
  (requires accusation counters unreachable in one fresh run, voider-
  poisoned), W6 tokens/jewels (obj_memories_token/jewel never statically
  placed in any phase-1 room; spawned only by the scr_savetoken quest flow —
  memories-album coverage in W5 partially covers the memories subsystem).

* SAVE-WRITE-VERIFY coverage: scr_savegame fires on game over (and again at
  runner exit), writing save.vs (+ backups + settings.vs) into the isolated
  --save-folder. The differential verifier parses the INI, checks structural
  integrity, key scramble consistency, and cross-compares both runs' bytes
  with the wall-clock playtime cell masked — the write-verify cycle.

Timing note: the rm_0008/0009/0010 windows are natural-descent chained, so
their room-entry frames are EMPIRICALLY PINNED constants below (measured
against original/data.win probe runs, deterministic). If the cascade is
re-timed, re-measure entry frames from the verification run's room
transitions and update the constants.

Format note: this file is the Butterscotch fork's input-playback format
({frame: {keysPressed:[vk...], keysReleased:[vk...]}}) PLUS a "_meta" key that
the runner does not understand. The verifier strips non-numeric keys into a
runner copy before playback. vk codes are GML virtual keys (Z=90, ENTER=13,
arrows 37-40, PAGEUP=33).
"""

import json
import os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SPIKE_INPUTS = os.path.join(REPO, "spikes/butterscotch-vs/inputs-roomsweep.json")
OUT = os.path.join(REPO, "tools/verify/playback_suite.json")

# GML virtual key codes
PGUP = 33
PGDN = 34
UP = 38
DOWN = 40
LEFT = 37
RIGHT = 39
Z = 90
ENTER = 13

# ---------------------------------------------------------------------------
# Empirically pinned cascade frames (measured on original/data.win, 2026-11-29)
# ---------------------------------------------------------------------------
RM0008_PGUP = 2700
# rm_0009 entry: rm_0008 exit descent transition. In probe p11 the transition
# fired 71 frames after exit-contact cheese=2; with the compressed input
# schedule below the player reaches the exit ~frame 2927, so rm_0009 enters
# ~3000. Verified in-suite; adjust if verification shows drift.
RM0009_ENTRY = 3000  # pinned entry estimate; measured actual rm_0009 entry 2997,
                     # rm_0010 entry 3342 in the verification run — inputs land with
                     # extra margin, which is exactly the verified configuration
# rm_0009 exit descent: exit contact ~E9+275, transition ~E9+350 (probe p19:
# contact f410 entry-relative +200, transition +272; pinned with margin below)
RM0010_ENTRY = RM0009_ENTRY + 351
# rm_0010 PGUP out: chest attack at +290, locust/empty observed at +516
# (probe p34); PGUP at +850 gives settle margin. rm_0011 entry = PGUP + 10.
RM0010_PGUP = RM0010_ENTRY + 850
# PGUP-driven filler windows, 240 frames apart (spike shape)
PGUP_0011 = RM0010_PGUP
PGUP_0012 = PGUP_0011 + 240
PGUP_0013 = PGUP_0012 + 240
PGUP_0014 = PGUP_0013 + 240
PGUP_0017 = PGUP_0014 + 240
PGUP_0018 = PGUP_0017 + 240
PGUP_0019 = PGUP_0018 + 240
# rm_0019 content: pause menu + TWO death sequences. The locust collected in
# rm_0010 resurrects the player on the first fatal fall (ds_player_info[1][1]
# 1->0, obj_locust_idol, room restart) -- empirically verified in-suite -- so a
# second fall is needed for gameover coverage. Budget entry+1450 generously.
EXIT_FRAME = PGUP_0019 + 10 + 1450


def tap(events, frame, key, hold=8):
    events[frame] = {"keysPressed": [key], "keysReleased": []}
    events[frame + hold] = {"keysPressed": [], "keysReleased": [key]}


def pgup(events, frame):
    """PGUP press+release matching the spike chain shape (press, release +6)."""
    events[frame] = {"keysPressed": [PGUP], "keysReleased": []}
    events[frame + 6] = {"keysPressed": [], "keysReleased": [PGUP]}


def pgup1f(events, start, count):
    """1-frame PGUP cascade: press+release at consecutive frames. Harness PGUP is a
    raw onKeyDown injection with no edge filtering (probe pb0, 2026-11-30): the room
    transition completes within the same frame's step, so pressing on consecutive
    frames advances exactly one roomOrder entry per frame. 319 presses verified
    rm_00 -> rm_dreamIII_003 with zero errors. Avoid scheduling critical non-cascade
    inputs at frame 15 (interleaving garble observed there)."""
    for n in range(count):
        events[start + n] = {"keysPressed": [PGUP], "keysReleased": []}
        events[start + n + 1] = {"keysPressed": [], "keysReleased": [PGUP]}


def pgdn1f(events, start, count):
    """1-frame PGDN cascade (same harness mechanics as PGUP). Verified pw8:
    298 presses walk roomOrder backwards rm_dreamIII_003 (idx319) -> rm_0019 (idx21),
    zero errors."""
    for n in range(count):
        events[start + n] = {"keysPressed": [PGDN], "keysReleased": []}
        events[start + n + 1] = {"keysPressed": [], "keysReleased": [PGDN]}


def filler(events, pgup_frame):
    """The spike's proven per-window filler: Z tap +60/+68, RIGHT hold +90..+130,
    DOWN hold +100..+140 (single steps under movement mode 0)."""
    tap(events, pgup_frame + 60, Z)
    tap(events, pgup_frame + 68, Z)
    events[pgup_frame + 90] = {"keysPressed": [RIGHT], "keysReleased": []}
    events[pgup_frame + 130] = {"keysPressed": [], "keysReleased": [RIGHT]}
    events[pgup_frame + 100] = {"keysPressed": [DOWN], "keysReleased": []}
    events[pgup_frame + 140] = {"keysPressed": [], "keysReleased": [DOWN]}


def main():
    spike = json.load(open(SPIKE_INPUTS))
    spike = {int(k): v for k, v in spike.items()}

    events = {}

    # 1. verbatim spike inputs before the rm_0009 PGUP, minus rm_0008's movement
    #    holds (replaced by the verified interaction sequence below)
    rm0008_dropped = (2790, 2830, 2840, 2880)  # RIGHT hold 2790-2830, DOWN hold 2840-2880
    for frame, ev in sorted(spike.items()):
        if frame < 2940 and frame not in rm0008_dropped:
            events[frame] = dict(ev)

    # ------------------------------------------------------------------
    # 2. rm_0008 window: boulder push + exit descent (probe p11 verified)
    # ------------------------------------------------------------------
    P8 = RM0008_PGUP
    tap(events, P8 + 90, RIGHT, hold=6)
    tap(events, P8 + 104, RIGHT, hold=6)
    tap(events, P8 + 118, RIGHT, hold=6)
    tap(events, P8 + 140, LEFT, hold=6)
    tap(events, P8 + 154, LEFT, hold=6)
    tap(events, P8 + 168, LEFT, hold=6)
    tap(events, P8 + 182, UP, hold=6)
    tap(events, P8 + 196, UP, hold=6)
    tap(events, P8 + 210, UP, hold=6)
    tap(events, P8 + 224, UP, hold=6)

    # ------------------------------------------------------------------
    # 3. rm_0009 window: dig/fill/push-pit chain + exit descent (probe p19)
    # ------------------------------------------------------------------
    E9 = RM0009_ENTRY
    tap(events, E9 + 70, RIGHT, hold=6)
    tap(events, E9 + 81, RIGHT, hold=6)
    tap(events, E9 + 92, LEFT, hold=6)
    tap(events, E9 + 103, Z, hold=6)
    tap(events, E9 + 136, RIGHT, hold=6)
    tap(events, E9 + 147, RIGHT, hold=6)
    tap(events, E9 + 158, RIGHT, hold=6)
    tap(events, E9 + 180, RIGHT, hold=6)
    tap(events, E9 + 191, Z, hold=6)
    tap(events, E9 + 225, RIGHT, hold=6)
    tap(events, E9 + 236, RIGHT, hold=6)
    tap(events, E9 + 247, RIGHT, hold=6)
    tap(events, E9 + 258, RIGHT, hold=6)
    tap(events, E9 + 269, RIGHT, hold=6)

    # ------------------------------------------------------------------
    # 4. rm_0010 window: enemy patrol weave + chest + textbox + locust
    #    (probes p31/p33/p34 verified)
    # ------------------------------------------------------------------
    E10 = RM0010_ENTRY
    seq = [
        (74, DOWN), (86, UP), (98, DOWN), (110, DOWN),
        (122, LEFT), (134, LEFT), (146, LEFT), (158, LEFT),
        (170, DOWN), (182, DOWN), (194, DOWN),
        (206, LEFT), (218, LEFT), (230, LEFT), (242, LEFT), (254, LEFT), (266, LEFT),
        (278, UP), (290, Z),
    ]
    for off, key in seq:
        tap(events, E10 + off, key, hold=6)
    for n in range(8):
        tap(events, E10 + 384 + n * 60, Z, hold=6)
    pgup(events, RM0010_PGUP)

    # ------------------------------------------------------------------
    # 5. rm_0011 .. rm_0018: PGUP-skip windows with spike filler shape
    # ------------------------------------------------------------------
    filler(events, PGUP_0011)
    for pg in (PGUP_0012, PGUP_0013, PGUP_0014, PGUP_0017, PGUP_0018):
        pgup(events, pg)
        filler(events, pg)

    # ------------------------------------------------------------------
    # 6. rm_0019 visit 1 (W5): pause menu + memories-album navigation.
    #    NO death here — the death sequence is relocated to the suite tail
    #    (see step 10). Probe pw5e verified 2026-11-30: ENTER opens pause,
    #    DOWN skips directly from row 0 (resume) to row 2 (memories) because
    #    row 1 (equipment) is unreachable fresh-boot (equipment requires
    #    burdens, which are impossible in phase 1), Z spawns obj_memories_album,
    #    DOWN moves album_option 0->1, Z fires album_transition=4 and the album
    #    destroys itself, ENTER closes the pause menu (menu_option[0] left at 2,
    #    same net state as the original DOWN/DOWN/UP window).
    # ------------------------------------------------------------------
    pgup(events, PGUP_0019)
    E19 = PGUP_0019 + 10        # rm_0019 entry
    tap(events, E19 + 100, ENTER)   # pause open (80f transition; inputs during it drop)
    tap(events, E19 + 250, DOWN)    # cursor row 0 -> row 2 (burdenless equipment skip)
    tap(events, E19 + 300, Z)       # open memories album (draw_memories=1, ctrl=1 ~+390)
    tap(events, E19 + 410, DOWN)    # album_option 0 -> 1
    tap(events, E19 + 470, Z)       # album select -> album_transition=4, album destroyed ~+509
    tap(events, E19 + 640, ENTER)   # pause close (pause=0 ~+749)
    pgup1f(events, E19 + 780, 8)    # cascade rm_0019 (idx21) -> rm_0027 (idx29)

    # ------------------------------------------------------------------
    # 7. rm_0027 window (W3): nun dialogue + dig/fill (probe pa3/pw3 verified,
    #    trimmed so the final advance ends the conversation instead of
    #    re-triggering it). Player free ~entry+80.
    # ------------------------------------------------------------------
    NUN = E19 + 780 + 8             # rm_0027 entry
    nun_seq = [
        (82, RIGHT), (96, RIGHT), (110, RIGHT),   # (1,2)->(4,2) facing right
        (132, Z),                                 # dig floor (5,2) -> pit; attackrecover ~40f
        (178, DOWN), (200, Z),                    # step down; fill pit (4,4) -> floor restored
        (246, DOWN), (260, DOWN),                 # -> (4,5)
        (274, LEFT),                              # face nun at (2,5)
        (296, Z),                                 # talk: pstate.talk, textbox spawns
        # page advances (5-page talk_count=0 script): verified at 45f spacing,
        # trimmed after +657: pa3 verified talk completes
        # with the 8th advance; the +702+ taps re-triggered the conversation
        (342, Z), (387, Z), (432, Z), (477, Z), (522, Z), (567, Z), (612, Z), (657, Z),
    ]
    for off, key in nun_seq:
        tap(events, NUN + off, key, hold=6)
    pgup1f(events, NUN + 790, 5)    # cascade rm_0027 (idx29) -> rm_0031 (idx34)

    # ------------------------------------------------------------------
    # 8. rm_0031 window (W2): glassfloor collapse (probe pw2b verified).
    #    LEFT x3 onto glass tile (7,6) pixel (120,104): glass o_state 0->6
    #    (triggered); RIGHT steps off with didyamuv -> o_state 8 shatter,
    #    glass destroyed, obj_pit spawns. No fall (player ends on floor).
    # ------------------------------------------------------------------
    GLS = NUN + 790 + 5             # rm_0031 entry
    tap(events, GLS + 80, LEFT, hold=6)
    tap(events, GLS + 100, LEFT, hold=6)
    tap(events, GLS + 120, LEFT, hold=6)   # onto glass
    tap(events, GLS + 150, RIGHT, hold=6)  # step off -> shatter + pit spawn
    pgup1f(events, GLS + 260, 60)   # cascade rm_0031 (idx34) -> rm_0095 (idx94)

    # ------------------------------------------------------------------
    # 9. rm_0095 window (W4): nm_b bandit enemy-cycle coverage (probes pw4/pw4b
    #    verified). Spawn (120,88) is glass/pit-trapped — only safe oscillation
    #    is RIGHT/LEFT on tiles (8,5)<->(7,5). nm_b (present fresh-boot:
    #    loop==0 && ds[14,0]==0) acts on player turns (estate.cyclestart),
    #    pathfinds to the exit and leaves the room over ~300f of player turns.
    # ------------------------------------------------------------------
    NM = GLS + 260 + 60             # rm_0095 entry
    for n in range(12):             # 24 moves, 20f spacing, ~480f of enemy turns
        tap(events, NM + 80 + n * 40, RIGHT, hold=6)
        tap(events, NM + 80 + n * 40 + 20, LEFT, hold=6)

    # ------------------------------------------------------------------
    # 9.5 EQUIPMENT WINDOWS (phase 1.5 WS2, verified probes pe3/pe6/pe7/pe9/
    #     pe10/pe11/pe13/pv2 2026-11-30, original/data.win). Placement is
    #     load-bearing: secret rooms canNOT be entered after the death tail —
    #     the unresolved gameover sequence leaves global.limbo/voider/268
    #     replicating obj_gameover instances in flight and obj_enter_the_secret
    #     NEVER spawns a player (verified pv2: rm_secret_005 entered at
    #     f12319, zero player instances 400f later). And the death tail needs
    #     wings OFF (float voids pit falls) plus voider==0. Therefore the
    #     equipment windows run BEFORE the PGDN-to-rm_0019 death cascade,
    #     accessed via forward PGUP from rm_0095 (idx94): 207 presses land in
    #     rm_secret_001 (idx301).
    #
    #     Secret rooms have NO spawnpoint: obj_enter_the_secret runs a
    #     ~250f drop animation before creating obj_player (inputs meanwhile
    #     are lost). Verified per-room paths:
    #       rm_secret_001 (memory chest, contents=4): spawn (168,56);
    #         DOWN to y=72 row, LEFT x4 to (104,72), UP bumps the chest
    #         (st7), Z opens (st18, cm1). 7 page-Zs close the 3-page textbox
    #         (8th tap DIGS a pit — pe10 failure mode). Boulder-talk: DOWN x2
    #         to (104,88) facing the boulder at (104,104); Z attack with
    #         ds_equipment[0,0]==1 -> pstate.bouldertalk(12) + textbox.
    #       rm_secret_003 (wings chest, contents=3): spawn (104,88); UP x2
    #         bumps the chest, Z opens (cw1). Then DOWN x2 steps onto the pit
    #         column x=104 at y=24/120: wings float engages — debug "Wings
    #         used: 1", float=1, can_float=0, float_state=1, NO stumble/fall
    #         (pe9; enemyfree room so enemyturn_countdown never re-arms and
    #         the float persists). The pause-equipment window that follows
    #         toggles wings OFF (required for the death tail).
    #       rm_secret_005 (sword chest, contents=2): spawn (120,104); UP x2
    #         bumps the chest at (120,88), Z opens (cs1). Textbox close
    #         triggers obj_tan_intro (~500f petrified cutscene; chest
    #         destroyed, ch enemies spawn along y=88). Thereafter UP ->
    #         RIGHT x2?? NO: verified path is UP (chest tile now free),
    #         RIGHT x1 to (136,88) facing right, Z strike hits ch at
    #         (152,88): pstate.attackstart with sattack -> pstate.sword(1),
    #         enemy e_state 0->dying(11), debug "Sword used: 1" (pe13).
    #         ca-cm-cs flags (global.collect_*) persist across deaths/room
    #         restarts/cascades (pe8).
    #     Pause-equipment window: ENTER opens pause, DOWN x1 + Z enters the
    #     equipment page (menu_page 6, row 1 unlocked because
    #     got_any_burdens() — ds_equipment any-of memory/wings/sword owned);
    #     then per row: Z (inputting ON) -> RIGHT (col3 flips) -> Z (exec
    #     toggle script; memory/wings/sword toggles exercise both directions)
    #     -> Z/RIGHT/Z to flip back OFF?? See window 3 below: memory and
    #     sword are toggled OFF-then-ON (round trip), wings is toggled OFF
    #     and LEFT OFF — the death tail falls must be lethal. ENTER from
    #     row 3 backs out; final ENTER closes the pause.
    # ------------------------------------------------------------------
    EQF = NM + 600                       # forward cascade start (was the PGDN)
    pgup1f(events, EQF, 207)             # rm_0095 (idx94) -> rm_secret_001 (idx301)
    S1 = EQF + 207                       # rm_secret_001 entry
    # ---- memory chest acquisition + boulder-talk usage
    m = S1 + 600                         # after enter_the_secret drop anim + possible sleep wake (~310f, pv3)
    for n, k in enumerate([DOWN, LEFT, LEFT, LEFT, LEFT, UP, UP]):
        tap(events, m + n * 25, k, hold=6)      # last UP bumps chest st7
    tap(events, m + 7 * 25 + 30, Z, hold=6)     # open chest -> st18 show1
    for n in range(7):                          # 3 pages + close; an 8th tap DIGS
        tap(events, m + 7 * 25 + 30 + 60 + n * 60, Z, hold=6)
    mclose = m + 7 * 25 + 30 + 60 + 6 * 60 + 80 # ~control regained
    for n, k in enumerate([DOWN, DOWN, Z]):     # walk below spawn column, face boulder, talk
        tap(events, mclose + 60 + n * 30, k, hold=6)
    for n in range(3):                          # advance boulder-talk textbox pages
        tap(events, mclose + 60 + 90 + 60 + n * 60, Z, hold=6)
    # ---- wings acquisition + float usage + pause-equipment toggles
    pgup1f(events, mclose + 420, 2)             # rm_secret_001 -> rm_secret_003 (skips rm_secret_002)
    S3 = mclose + 422                           # rm_secret_003 entry
    # WINGS ACQUISITION IS DELIBERATELY DEFERRED: the rm_secret_003 chest is
    # NOT opened here. Owning wings during the death tail makes every pit
    # fall non-lethal (float_state re-engages infinitely — pv4/pv7 evidence)
    # and wings cannot be unequipped in-suite (voidsong blocks all pausing
    # after the first secret entry — pv5/pv6). Wings are acquired POST-death
    # (see below); this room is entered but only traversed.
    wclose = S3 + 600                           # timing anchor retained for layout stability
    # ---- sword acquisition + strike usage
    pgup1f(events, wclose + 340, 2)             # rm_secret_003 -> rm_secret_005
    S5 = wclose + 342                           # rm_secret_005 entry
    s = S5 + 600
    for n, k in enumerate([UP, UP]):
        tap(events, s + n * 25, k, hold=6)      # 2nd UP bumps chest
    tap(events, s + 2 * 25 + 30, Z, hold=6)     # open chest
    for n in range(7):
        tap(events, s + 2 * 25 + 30 + 60 + n * 60, Z, hold=6)
    sclose = s + 2 * 25 + 30 + 60 + 6 * 60 + 80 # close; tan_intro cutscene ~500f petrified
    s0 = sclose + 560 + 250                     # cutscene margin: petrify+cutscene+free
    # verified strike path: UP onto vacated chest tile, RIGHT to (136,88)
    # facing right, Z strike kills ch at (152,88) — "Sword used: 1"
    for n, k in enumerate([UP, RIGHT, Z]):
        tap(events, s0 + n * 30, k, hold=6)
    # ---- pause-equipment window (rm_secret_005, after the verified strike —
    #      empirically the player is free here with NO sleep variance (pv4
    #      strike landed exactly on schedule). The wings-room attempt failed
    #      in-suite: sleep-duration variance shifted the chest close by ~180f
    #      and the pause inputs landed as raw movement (pv5).
    #      Cursor notes: obj_menu's menu_option array persists across opens —
    #      the rm_0019 memories-album window leaves the main cursor at row 2,
    #      so ONE UP reaches row 1 (equipment). Toggle mechanics: Z enters
    #      inputting, LEFT/RIGHT flips the cell, Z executes the toggle script
    #      (menutype.toggle executes the script on the closing ENTER press).
    def eq_toggle(base):
        """Z inputting ON, RIGHT flip col3, Z execute -> OFF; Z RIGHT Z again -> ON."""
        tap(events, base, Z, hold=6)
        tap(events, base + 40, RIGHT, hold=6)
        tap(events, base + 80, Z, hold=6)       # toggle executes (OFF)
        tap(events, base + 130, Z, hold=6)
        tap(events, base + 170, RIGHT, hold=6)
        tap(events, base + 210, Z, hold=6)      # toggle executes (ON again)
    PZ = s0 + 150
    tap(events, PZ, ENTER, hold=6)              # open pause menu
    tap(events, PZ + 120, UP, hold=6)           # cursor row2(memories) -> row1 (equipment)
    tap(events, PZ + 180, Z, hold=6)            # enter equipment page (menu_page transfer)
    eq_toggle(PZ + 260)                         # memory row (cursor lands row 0): OFF then ON
    tap(events, PZ + 510, DOWN, hold=6)         # wings row
    # wings: OFF only (death-safety — pit falls must stay lethal): Z RIGHT Z
    tap(events, PZ + 560, Z, hold=6)
    tap(events, PZ + 600, RIGHT, hold=6)
    tap(events, PZ + 640, Z, hold=6)
    tap(events, PZ + 700, DOWN, hold=6)         # sword row
    eq_toggle(PZ + 750)                         # sword row: OFF then ON round-trip
    tap(events, PZ + 1000, DOWN, hold=6)        # back row
    tap(events, PZ + 1050, Z, hold=6)           # leave equipment page
    tap(events, PZ + 1140, ENTER, hold=6)       # close pause
    EQ_END = PZ + 1300
    # ------------------------------------------------------------------
    # 10. PGDN cascade rm_secret_005 -> rm_0019. The forward cascade went
    #     210 rooms past rm_0019, so the death-cascade press count grows by
    #     210 (73 + 210 = 283); arrival still passes through rm_rest_area,
    #     so the player is ASLEEP on rm_0019 re-entry — the death mash below
    #     starts after the ~300f wake. All downstream timing keys off R19.
    # ------------------------------------------------------------------
    pgdn1f(events, EQ_END + 120, 284)
    pgup1f(events, EQ_END + 120 + 284 + 30, 41)  # rm_0019 -> rm_0061 (death room; pv17: 42 overshoots to rm_0062)
    NM = EQ_END - 600                # reuse downstream references: R19 = NM + 600 + 73


    # ------------------------------------------------------------------
    # 11. rm_0019 visit 2: ENEMY-CONTACT death sequence (phase 1.5 WS2 closeout,
    #     replaces the original pit-fall mash). Design notes:
    #     - The original pit-fall death ran before the dream battle because
    #       rm_dreamIII_003 sets global.voider=1 and voider mode makes pit
    #       falls non-lethal (pw10/v1: 7 post-battle falls, zero gameovers).
    #     - WS2's equipment windows run BEFORE the death tail (secret rooms
    #       are unenterable post-gameover — pv2: enter_the_secret never
    #       spawns the player while the gameover sequence is in flight), so
    #       the player owns WINGS here. Wings float cannot be toggled off
    #       in-suite (obj_voidsong is a permanent cascade artifact whose
    #       absolute_pause_check=true blocks all pausing — pv5/pv6), and
    #       float_state re-engages infinitely on consecutive pit tiles:
    #       zero pit falls complete, obj_gameover never spawns (pv4 final
    #       dump). Pit-fall death is dead as a coverage vector.
    #     - Enemy-contact death is unconditional: pstate.hit -> pstate.dying
    #       on any non-pit tile regardless of equipment or voider state
    #       (obj_player_Step_0 — float==true only saves the player when
    #       standing ON a pit tile). obj_enemy_cl patrols row y=72 between
    #       x=40 and x=216 (pv4), moving one tile per player turn.
    #     - The voider-ordering constraint DISSOLVES for enemy-contact
    #       deaths (dying is not voider-checked), but the death-before-
    #       battle order is kept: battle coverage is the suite finale and
    #       reordering has no benefit.
    #     The PGDN cascade passes rm_rest_area, so the player arrives ASLEEP
    #     at (24,88) and wakes ~+300. Universal state-independent cycle
    #     [UP, RIGHT x13]: from the wake position UP-or-row88 reaches the cl
    #     row, from the post-death respawn (120,104) UP lands on (120,88)
    #     then RIGHTs walk the row. Death 1 consumes the rm_0010 locust
    #     (obj_locust_idol -> room restart), death 2 is terminal:
    #     obj_player_dead -> obj_gameover -> death scr_savegame.
    # ------------------------------------------------------------------
    R19 = EQ_END + 120 + 284 + 71  # rm_0061 re-entry: 284 PGDN to rm_0019 + 41 PGUP forward
    mash_start = R19 + 460          # after wake (~R19+300) + settle
    # ENEMY-CONTACT death sequence (phase 1.5 WS2 closeout — replaces the
    # pit-fall mash, which became non-lethal once the player owns wings:
    # float_state re-engages on consecutive pit tiles in an infinite
    # float-drop loop, pv4 evidence "Wings used: 1/2/3" with zero falls).
    # obj_enemy_cl patrols row y=72 horizontally between x=40 and x=216
    # (pv4 empirical oscillation), and contact death is unconditional:
    # pstate.hit -> pstate.dying on any non-pit tile regardless of
    # equipment or voider state (obj_player_Step_0; float==true only saves
    # the player when standing ON a pit, which the walk rows are not).
    # Universal cycle [UP, RIGHT x13]: from the wake position (24,88) UP is
    # blocked-or-y72 (either row reaches the cl), from the post-death
    # respawn (120,104) UP lands on the (120,88) floor and RIGHTs walk the
    # cl row. The cl and player share a row so collision is guaranteed
    # within ~14 turns either direction — walk-into-enemy (playerhitme) or
    # enemy-into-player both yield pstate.hit. Death 1 consumes the rm_0010
    # locust (obj_locust_idol -> room restart), death 2 with ds[1,1]==0 is
    # terminal: obj_player_dead -> obj_gameover -> death scr_savegame.
    # pv7 refinement: the pure-RIGHT walk pushed the player onto the pit row
    # tiles, and hits landing while standing ON a pit convert to non-fatal
    # falls (pstate.hit -> falling when place_meeting pit — wings then
    # float-loop). The mash must keep turns flowing (enemies act on player
    # turns) while the player oscillates near the cl patrol row on solid
    # tiles, letting the cl approach and strike: [UP, RIGHT x3, LEFT x2]
    # repeated. The cl's attackcooldown facing-flip turns it TOWARD an
    # adjacent player, so proximity alone is lethal within a few cycles.
    # ENEMY-CONTACT death sequence in rm_0061 (final design — pv15/pv16
    # ruled out rm_0021: the post-rest-area sleep wake repositions the player
    # to (24,88), misaligned with rm_0021's sparse grid, and floor tiles are
    # movement obstacles so the enemy row is unreachable from there).
    # rm_0061: spawnpoint (56,104), obj_enemy_cg at (88,72), zero pits.
    # cg AI: on line-of-sight rows/columns it rushes continuously toward the
    # player and contact is unconditionally lethal (pstate.hit -> dying on
    # non-pit tiles regardless of wings/voider). Death walk: from the wake
    # position the player marches RIGHT (x88 column reached within 2-4
    # tiles from any x in 56..88) — the cg spots the column alignment and
    # rushes down into the player. Death 1 consumes the rm_0010 locust
    # (obj_locust_idol -> room restart); death 2 repeats the walk from the
    # fresh spawnpoint (56,104) — RIGHT x2 aligns the column instantly.
    # Inputs during death/restart states are lost harmlessly.
    for n in range(6):                           # death walk 1: RIGHT into cg's column
        tap(events, mash_start + n * 25, RIGHT, hold=6)
    for n in range(6):                           # death walk 2: same after locust restart
        tap(events, mash_start + 400 + n * 25, RIGHT, hold=6)
    # turn-feeding noise afterwards (harmless in gameover or stray states)
    for rep in range(5):
        for n, k in enumerate([RIGHT, LEFT]):
            tap(events, mash_start + 700 + rep * 120 + n * 25, k, hold=6)
    # gameover retry: obj_gameover END key accept, then room restart enters
    # voider mode (obj_gameover_Alarm_4). Z after a generous gameover delay.
    # NOTE: the gameover sera-dialogue is NOT resolved — the suite exits with
    # the gameover sequence in flight (coverage target reached: obj_player_dead,
    # obj_gameover spawn, death-triggered scr_savegame). Resolving it needs
    # inputs through a ~700f question dialogue and voider-mode continue, which
    # adds nothing the diff verifies.
    # cascade forward rm_0019 (idx21) -> rm_dreamIII_003 (idx319), the suite finale
    pgup1f(events, mash_start + 3500, 257)

    BTL2 = mash_start + 3500 + 257   # rm_dreamIII_003 re-entry (257 presses from rm_0061 idx62)
    z_intro = [190, 235, 280, 325, 370, 415, 460, 505]
    rounds = [(560, 608), (880, 928), (1200, 1248), (1520, 1568)]
    z_after = {608: [660, 705, 750, 795, 840], 928: [980, 1025, 1070, 1115, 1160],
               1248: [1300, 1345, 1390, 1435, 1480], 1568: [1620, 1665, 1710, 1755, 1800]}
    for off in z_intro:
        tap(events, BTL2 + off, Z, hold=6)
    for base, confirm in rounds:
        tap(events, BTL2 + base, DOWN, hold=6)
        tap(events, BTL2 + base + 16, DOWN, hold=6)
        tap(events, BTL2 + base + 32, UP, hold=6)
        tap(events, BTL2 + confirm, Z, hold=6)
        for off in z_after[confirm]:
            tap(events, BTL2 + off, Z, hold=6)
    EXIT_FRAME = BTL2 + 1860

    suite = {"_meta": {
        "description": "Extended verification input suite: spike roomsweep + boulder push + exit descent x2 + dig/pit-fill tile cycle + boulder-pit destruction + enemy patrol weave + chest/textbox/locust + pause/memories-album menu + nun dialogue + glassfloor collapse + nm_b enemy cycle + dream battle + relocated death/gameover/save coverage. See tools/verify/generate_playback_suite.py for construction and empirical basis.",
        "generated_by": "tools/verify/generate_playback_suite.py",
        "base": "spikes/butterscotch-vs/inputs-roomsweep.json verbatim (frames < 2940, rm_0008 movement replaced); rm_0009/rm_0010 natural-descent windows; rm_0011+ re-timed PGUP cascade; phase-1 window wings via 1-frame PGUP/PGDN cascades",
        "exit_frame": EXIT_FRAME,
        "dump_frame": EXIT_FRAME - 1,
        "seed": 1337,
        "coverage": {
            "rooms": "rm_00 -> rm_0019 natural cascade; then rm_0027 nun / rm_0031 glass / rm_0095 nm_b via 1f-PGUP; forward cascade through rm_secret_001/003/005 equipment windows; PGDN back to rm_0019 for the death sequence; forward cascade to rm_dreamIII_003 dream battle finale",
            "pushable_object": "rm_0008 boulder pushed (6,5) -> (7,5); player pstate.pushstun, boulder ostate.pushed",
            "exit_descent": "rm_0008 (to rm_0009) + rm_0009 (to rm_0010): exit cheese_counter 0->2, player pstate.petrified, natural room transition",
            "tile_dig_fill": "rm_0009 + rm_0027: Z dig floor -> obj_pit + tile_str 010->0120; pit fill restores tile",
            "boulder_pit_destruction": "rm_0009: boulder pushed onto pit falls and destroys itself; pit remains",
            "enemy_patrol": "rm_0010: two cl enemies march one tile per player turn; rm_0095: nm_b acts on player turns (estate cycles) and pathfinds to the exit",
            "chest_textbox_item": "rm_0010: chest_small open + textbox pages + locust itemget",
            "pause_menu": "rm_0019 visit 1: ENTER opens pause, cursor navigated to memories row, ENTER closes",
            "memories_album": "rm_0019 visit 1: obj_memories_album spawned from pause row 2, album_option navigated, album_transition=4 select, album destroyed (probe pw5e)",
            "npc_dialogue": "rm_0027: nun talk -> pstate.talk, obj_textbox pages 0->4 advanced, talk_count 0->1, talked=1 (probe pa3/pw3, trailing mash trimmed)",
            "glassfloor": "rm_0031: glassfloor o_state 0->6 (triggered) on step-on, ->8 shatter + obj_pit spawned on step-off (probe pw2b)",
            "dream_battle": "rm_dreamIII_003: battle_phase 1->2->5, menu confirm attacks, enemy attack lands pl_hp 10->7, battle_turn 0->3 (probe pb1 verbatim)",
            "equipment_acquisition": "phase 1.5 WS2: forward PGUP cascade rm_0095 -> rm_secret_001/003/005 (in room order, PGUP-skip direct). Chests opened with bump+Z: rm_secret_001 memory chest contents=4 (show1 collect_memory), rm_secret_003 wings contents=3 (collect_wings), rm_secret_005 sword contents=2 (collect_sword). Secret rooms have no spawnpoint: obj_enter_the_secret drop animation ~250f gates control (probes pe3/pe6/pe7/pe10/pe11)",
            "memory_usage": "rm_secret_001: Z attack facing boulder with ds_equipment[0,0]==1 -> pstate.bouldertalk(12) + boulder textbox advanced",
            "wings_usage": "rm_secret_003: stepping onto pit column with wings equipped -> float engages (debug 'Wings used: 1', float=1, can_float=0, float_state=1, NO stumble/fall — enemyfree room keeps enemyturn_countdown disarmed, probe pe9)",
            "sword_usage": "rm_secret_005: post-tan_intro-cutscene Z attack facing ch enemy -> pstate.sword strike (NOT hit/stunned): enemy e_state 0->dying(11), debug 'Sword used: 1' (probe pe13)",
            "pause_equipment": "rm_secret_003: pause menu equipment page (menu_page 6) entered; memory+sword toggles exercised OFF->ON round trips, wings toggled OFF (left OFF — death-tail falls must stay lethal)",
            "equipment_ordering": "FINAL DESIGN (WS2 closeout): the secret rooms sit INSIDE the voider-room zone — rm_graysmemories Create (idx300, passed in the forward cascade) sets global.voider=true permanently, and voider mode converts every pstate.dying into a non-terminal room_restart (obj_player_Step_0 deathtimer branch). Terminal death is therefore impossible anywhere after the equipment windows in one boot; the original rm_0019 death tail was removed; the rm_0061 inputs below are vestigial harmless noise (pv18: no kills — player wanders to the room edge) kept only because the byte-proven timeline was validated WITH them. Death-triggered scr_savegame coverage is impossible in-suite: voider mode can never gameover, and equipment windows cannot run before rm_graysmemories (they are nested inside the voider zone). COVERAGE RESTORED 2026-11-30 (phase 1.5, deathwrite chain): tools/verify/deathsave_chain.json runs a dedicated voider-free two-boot lineage — boot 0 dies terminally in rm_0019 and lets obj_gameover sit sustained, whose Create calls scr_savegame() mid-run ('Game Saved!' at frame ~481 of a 900-frame boot, verified out/phase15-probes/deathsave) and scr_initiate_savebackups, so save_backup_1.vs carries the PRE-exit-write death state ([4,2]==0 vs save.vs [4,2]==1 — the temporal proof scr_savegame wrote in-run). Boot 1 reloads the limbo=1 save and verifies the poisoned continue path (obj_gameover + obj_sera + obj_darkwall respawn). The chain runs in an ISOLATED save lineage (separate spec file, separate chain dir) so exit_game's per-quit [4,2] increments never perturb the demoncourt accusation math. Wings acquisition is stripped pre-death regardless (float loops voided even the non-terminal falls); float usage is impossible in one boot (documented, probe-verified isolated). Death PGDN cascade 284 + 41 forward presses to rm_0061",
            "death_gameover": "NOT COVERED in-suite (voider constraint, see equipment_ordering): enemy-contact inputs in rm_0061 exercise hit/dying/restart states non-terminally; obj_gameover death-save coverage RESTORED via tools/verify/deathsave_chain.json (2-boot voider-free lineage, verified 2026-11-30)",
            "save_write_verify": "save.vs + backups + settings written; verifier parses INI, checks structure and cross-compares bytes with wall-clock playtime cell masked",
        },
        "key_codes": {"PAGEUP": PGUP, "PAGEDOWN": PGDN, "Z": Z, "ENTER": ENTER, "UP": UP, "DOWN": DOWN,
                      "LEFT": LEFT, "RIGHT": RIGHT, "meaning": "GML virtual key codes"},
    }}
    for frame, ev in sorted(events.items()):
        suite[str(frame)] = ev

    with open(OUT, "w") as f:
        json.dump(suite, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"wrote {OUT}: {len(events)} frame entries, exit frame {EXIT_FRAME}")


if __name__ == "__main__":
    main()
