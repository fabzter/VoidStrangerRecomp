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

* rm_0019 window: unchanged from the original suite — pause menu open /
  cursor navigation / close, then the fatal RIGHT/DOWN walk into the pit at
  (8,6): fall -> death -> obj_gameover + death-triggered scr_savegame.
  PAUSE/MENU + death/gameover coverage. Locust state carried from rm_0010 is
  identical across both runs (deterministic), so it does not affect the diff.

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
    # also drop the spike's rm_0008 filler Z taps/movement if they collide with
    # the new sequence — the spike Z taps at +60/+68 (2760/2768) are kept:
    # attack-attempt coverage, empirically harmless (they precede first move).

    # ------------------------------------------------------------------
    # 2. rm_0008 window: boulder push + exit descent (probe p11 verified)
    #    Player free ~2770. Move spacing 14f (proven).
    # ------------------------------------------------------------------
    P8 = RM0008_PGUP
    tap(events, P8 + 90, RIGHT, hold=6)    # 2790: step right
    tap(events, P8 + 104, RIGHT, hold=6)   # 2804: step right
    tap(events, P8 + 118, RIGHT, hold=6)   # 2818: push boulder (6,5)->(7,5)
    tap(events, P8 + 140, LEFT, hold=6)    # 2840: back left
    tap(events, P8 + 154, LEFT, hold=6)
    tap(events, P8 + 168, LEFT, hold=6)
    tap(events, P8 + 182, UP, hold=6)      # climb column x=1 to exit
    tap(events, P8 + 196, UP, hold=6)
    tap(events, P8 + 210, UP, hold=6)
    tap(events, P8 + 224, UP, hold=6)      # step onto exit (1,1); descent follows

    # ------------------------------------------------------------------
    # 3. rm_0009 window: dig/fill/push-pit chain + exit descent
    #    (probe p19 verified). Entry relative, player free ~entry+70.
    # ------------------------------------------------------------------
    E9 = RM0009_ENTRY
    tap(events, E9 + 70, RIGHT, hold=6)    # walk right
    tap(events, E9 + 81, RIGHT, hold=6)
    tap(events, E9 + 92, LEFT, hold=6)     # step back, face left
    tap(events, E9 + 103, Z, hold=6)       # dig tile behind (2,1) -> pit
    tap(events, E9 + 136, RIGHT, hold=6)   # return right (attackrecover done)
    tap(events, E9 + 147, RIGHT, hold=6)
    tap(events, E9 + 158, RIGHT, hold=6)   # push boulder (6,1) into pit (7,1)
    tap(events, E9 + 180, RIGHT, hold=6)   # walk onto vacated boulder tile
    tap(events, E9 + 191, Z, hold=6)       # fill the (7,1) pit with stored tile
    tap(events, E9 + 225, RIGHT, hold=6)   # walk to exit
    tap(events, E9 + 236, RIGHT, hold=6)
    tap(events, E9 + 247, RIGHT, hold=6)
    tap(events, E9 + 258, RIGHT, hold=6)
    tap(events, E9 + 269, RIGHT, hold=6)   # step onto exit (11,1); descent follows

    # ------------------------------------------------------------------
    # 4. rm_0010 window: enemy patrol weave + chest + textbox + locust
    #    (probes p31/p33/p34 verified). Player free ~entry+74.
    # ------------------------------------------------------------------
    E10 = RM0010_ENTRY
    seq = [
        (74, DOWN),   # t1: first step down; cl enemy spends its turn flipping
        (86, UP),     # t2: step back up while cl vacates the column tile
        (98, DOWN),   # t3: descend
        (110, DOWN),  # t4: descend onto the patrol row behind cl (4-tile lead)
        (122, LEFT),  # t5-t8: cross row y=3 behind the patrol
        (134, LEFT),
        (146, LEFT),
        (158, LEFT),
        (170, DOWN),  # t9-t11: descend column x=7
        (182, DOWN),
        (194, DOWN),
        (206, LEFT),  # t12-t17: bottom row to below the chest
        (218, LEFT),
        (230, LEFT),
        (242, LEFT),
        (254, LEFT),
        (266, LEFT),
        (278, UP),    # t18: blocked move into chest — face up
        (290, Z),     # t19: open chest -> pstate.chest, textbox spawns
    ]
    for off, key in seq:
        tap(events, E10 + off, key, hold=6)
    # textbox page advances (probe p34: pages flip ~100-120f apart at 60f taps)
    for n in range(8):
        tap(events, E10 + 384 + n * 60, Z, hold=6)
    # PGUP out to rm_0011
    pgup(events, RM0010_PGUP)

    # ------------------------------------------------------------------
    # 5. rm_0011 .. rm_0018: PGUP-skip windows with spike filler shape
    # ------------------------------------------------------------------
    for pg in (PGUP_0012, PGUP_0013, PGUP_0014, PGUP_0017, PGUP_0018, PGUP_0019):
        # rm_0011's own PGUP is the rm_0010 exit PGUP above; filler for rm_0011
        # is added here too (its window starts at PGUP_0011)
        pass
    filler(events, PGUP_0011)
    for pg in (PGUP_0012, PGUP_0013, PGUP_0014, PGUP_0017, PGUP_0018):
        pgup(events, pg)
        filler(events, pg)

    # ------------------------------------------------------------------
    # 6. rm_0019 window: pause menu + death sequence (original suite shape,
    #    re-timed to the cascade). Player free ~PGUP+80.
    # ------------------------------------------------------------------
    pgup(events, PGUP_0019)
    P19 = PGUP_0019
    tap(events, P19 + 100, ENTER)   # pause open
    tap(events, P19 + 180, DOWN)    # menu cursor nav
    tap(events, P19 + 220, DOWN)
    tap(events, P19 + 260, UP)      # net non-zero cursor position
    tap(events, P19 + 320, ENTER)   # pause close
    tap(events, P19 + 410, Z)       # attack tap (spike coverage)
    events[P19 + 480] = {"keysPressed": [RIGHT], "keysReleased": []}
    events[P19 + 520] = {"keysPressed": [], "keysReleased": [RIGHT]}
    events[P19 + 530] = {"keysPressed": [DOWN], "keysReleased": []}
    events[P19 + 570] = {"keysPressed": [], "keysReleased": [DOWN]}
    # SECOND fatal fall: the first fall triggers the locust resurrection
    # (obj_locust_idol -> room restart, player back at spawn (7,6) free ~P19+789
    # verified in-suite); walk right into the pit again with ds[1][1]==0 so the
    # death is terminal: obj_player_dead -> obj_gameover -> death-triggered save.
    tap(events, P19 + 800, RIGHT, hold=6)
    tap(events, P19 + 814, RIGHT, hold=6)

    suite = {"_meta": {
        "description": "Extended verification input suite: spike roomsweep + boulder push + exit descent x2 + dig/pit-fill tile cycle + boulder-pit destruction + enemy patrol weave + chest/textbox/locust + pause/menu open-close + death/gameover/save coverage. See tools/verify/generate_playback_suite.py for construction and empirical basis.",
        "generated_by": "tools/verify/generate_playback_suite.py",
        "base": "spikes/butterscotch-vs/inputs-roomsweep.json verbatim (frames < 2940, rm_0008 movement replaced); rm_0009/rm_0010 natural-descent windows; rm_0011+ re-timed PGUP cascade",
        "exit_frame": EXIT_FRAME,
        "dump_frame": EXIT_FRAME - 1,
        "seed": 1337,
        "coverage": {
            "rooms": "rm_00 -> rm_0019; PGUP skips except rm_0009/rm_0010 which are entered by natural exit descent",
            "pushable_object": "rm_0008 boulder pushed (6,5) -> (7,5); player pstate.pushstun, boulder ostate.pushed",
            "exit_descent": "rm_0008 (to rm_0009) + rm_0009 (to rm_0010): exit cheese_counter 0->2, player pstate.petrified, natural room transition",
            "tile_dig_fill": "rm_0009: Z dig floor (2,1) -> obj_pit + tile_str 010->0120 + pstate.attackrecover; later fill (7,1) pit -> tile restored, tile_str back to 010",
            "boulder_pit_destruction": "rm_0009: boulder pushed onto pit falls and destroys itself; pit remains",
            "enemy_patrol": "rm_0010: two cl enemies march one tile per player turn, reverse at blocked tiles; player weaves behind the patrol with exact turn pacing",
            "chest_textbox_item": "rm_0010: UP-facing Z opens chest_small (pstate.chest, checking=1, obj_textbox); 3 pages advanced with Z; chest empty=true, global.locust 0->1",
            "pause_menu": "rm_0019: ENTER opens pause, cursor navigated DOWN/DOWN/UP, ENTER closes",
            "death_gameover": "rm_0019: fatal pit fall -> obj_player_dead/obj_gameover -> death-triggered save",
            "save_write_verify": "save.vs + backups + settings written; verifier parses INI, checks structure and cross-compares bytes with wall-clock playtime cell masked",
        },
        "key_codes": {"PAGEUP": PGUP, "Z": Z, "ENTER": ENTER, "UP": UP, "DOWN": DOWN,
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
