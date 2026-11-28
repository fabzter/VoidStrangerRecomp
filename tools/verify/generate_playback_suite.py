#!/usr/bin/env python3
"""Generate tools/verify/playback_suite.json — the extended verification input suite.

This script is the canonical SOURCE of the suite; the JSON is its generated output
(committed so the gate needs no generation step). Re-run after changing anything:

    python3 tools/verify/generate_playback_suite.py

Construction (verified empirically against original/data.win, 2026-11-27/28):

* Frames < 2940 (rm_00 .. rm_0007 + rm_0008 entry): the spike's proven
  inputs-roomsweep.json verbatim. Every floor window is PGUP-skip driven:
  PAGEUP press at window start + release +6, Z tap +60/+68, a RIGHT hold
  +90..+130 and a DOWN hold +100..+140 — the spike's coverage pattern.

* rm_0008 window (2700-2999, enemy-free boulder maze — no other early floor is
  enemy-free): the spike's RIGHT/DOWN holds are REPLACED by three RIGHT taps at
  +100/+140/+180 (move, move, push). Empirically: spawn (3,5) -> (4,5) -> (5,5)
  -> push boulder at (6,5) to (7,5); player enters pstate.pushstun (7) and the
  boulder receives ostate.pushed (10) with o_move_x += 16. 60 frames of settle
  time are left before the PGUP to rm_0009. PUSHABLE-OBJECT INTERACTION coverage.

* Everything from the rm_0009-entering PGUP onward is shifted +60 frames to
  keep every later floor window exactly the spike's 240-frame shape (the sweep
  is self-similar, so a constant shift preserves it).

* rm_0019 window (shifted entry 4920): the spike's fatal RIGHT/DOWN movement is
  deferred so the player is alive and in pstate.free for:
    - +100 ENTER tap: PAUSE opens (global.pause=1, obj_menu transition)
    - +180/+220/+260 DOWN,DOWN,UP menu-cursor navigation (menu_option[0] ends
      non-zero — proves the pause menu accepts input)
    - +320 ENTER tap: pause closes (global.pause=0)
  then at +410/+500/+540 the spike's original Z/RIGHT/DOWN sequence runs, which
  (exactly as in the spike) walks the player into the pit at (8,6): fall ->
  death -> obj_gameover + death-triggered scr_savegame. PAUSE/MENU OPEN-CLOSE
  coverage + death/gameover coverage.
  Exit at 5800 (dump 5799): long after the gameover state settles.

* SAVE-WRITE-VERIFY coverage: scr_savegame fires on game over (and again at
  runner exit), writing save.vs (+ backups + settings.vs) into the isolated
  --save-folder. The differential verifier parses the INI, checks structural
  integrity, key scramble consistency, and cross-compares both runs' bytes
  with the wall-clock playtime cell masked — the write-verify cycle.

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
RIGHT = 39
Z = 90
ENTER = 13

# rm_0008 window constants (see module docstring)
RM0008_PGUP = 2700
RM0009_PGUP_SPIKE = 2940
SHIFT = 60
RM0019_PGUP_SHIFTED = 4920  # spike rm_0019 PGUP 4860 + SHIFT
EXIT_FRAME = 5800


def tap(events, frame, key, hold=8):
    events[frame] = {"keysPressed": [key], "keysReleased": []}
    events[frame + hold] = {"keysPressed": [], "keysReleased": [key]}


def main():
    spike = json.load(open(SPIKE_INPUTS))
    spike = {int(k): v for k, v in spike.items()}

    events = {}

    # 1. verbatim spike inputs before the rm_0009 PGUP, minus rm_0008's movement holds
    rm0008_dropped = (2790, 2830, 2840, 2880)  # RIGHT hold 2790-2830, DOWN hold 2840-2880
    for frame, ev in sorted(spike.items()):
        if frame < RM0009_PGUP_SPIKE and frame not in rm0008_dropped:
            events[frame] = dict(ev)

    # 2. rm_0008 push sequence: three RIGHT taps (move, move, push)
    tap(events, RM0008_PGUP + 100, RIGHT)   # 2800: step right onto (4,5)
    tap(events, RM0008_PGUP + 140, RIGHT)   # 2840: step right onto (5,5)
    tap(events, RM0008_PGUP + 180, RIGHT)   # 2880: push boulder (6,5) -> (7,5)
    # settle 2888..2999, then PGUP at 3000 (spike 2940 + SHIFT)

    # 3. everything from the rm_0009 PGUP onward, shifted +60 — except rm_0019's
    #    original movement inputs, which are re-timed explicitly below
    rm0019_spike_inputs = (4920, 4928, 4950, 4990, 5000, 5040)  # Z tap + RIGHT/DOWN holds
    for frame, ev in sorted(spike.items()):
        if frame >= RM0009_PGUP_SPIKE:
            if frame in rm0019_spike_inputs:
                continue
            events[frame + SHIFT] = dict(ev)

    # 4. rm_0019 interaction sequence (entry PGUP at 4920, release 4926 kept by shift)
    tap(events, RM0019_PGUP_SHIFTED + 100, ENTER)   # 5020: pause open
    tap(events, RM0019_PGUP_SHIFTED + 180, DOWN)    # 5100: menu cursor nav
    tap(events, RM0019_PGUP_SHIFTED + 220, DOWN)    # 5140: menu cursor nav
    tap(events, RM0019_PGUP_SHIFTED + 260, UP)      # 5180: menu cursor nav (net non-zero)
    tap(events, RM0019_PGUP_SHIFTED + 320, ENTER)   # 5240: pause close
    tap(events, RM0019_PGUP_SHIFTED + 410, Z)       # 5330: attack tap (spike coverage)
    # the spike's fatal RIGHT/DOWN holds into the pit at (8,6):
    events[RM0019_PGUP_SHIFTED + 480] = {"keysPressed": [RIGHT], "keysReleased": []}   # 5400
    events[RM0019_PGUP_SHIFTED + 520] = {"keysPressed": [], "keysReleased": [RIGHT]}   # 5440
    events[RM0019_PGUP_SHIFTED + 530] = {"keysPressed": [DOWN], "keysReleased": []}    # 5450
    events[RM0019_PGUP_SHIFTED + 570] = {"keysPressed": [], "keysReleased": [DOWN]}    # 5490

    suite = {"_meta": {
        "description": "Extended verification input suite: spike roomsweep + pause/menu open-close + menu cursor navigation + pushable-object interaction + death/gameover/save coverage. See tools/verify/generate_playback_suite.py for construction and empirical basis.",
        "generated_by": "tools/verify/generate_playback_suite.py",
        "base": "spikes/butterscotch-vs/inputs-roomsweep.json verbatim (frames < 2940, rm_0008 movement replaced)",
        "exit_frame": EXIT_FRAME,
        "dump_frame": EXIT_FRAME - 1,
        "seed": 1337,
        "coverage": {
            "rooms": "rm_00 -> rm_0019, 21 PGUP-driven transitions (boot, title sequence, 16 dungeon floors)",
            "pushable_object": "rm_0008 boulder pushed (6,5) -> (7,5); player pstate.pushstun",
            "pause_menu": "rm_0019: ENTER opens pause, cursor navigated DOWN/DOWN/UP, ENTER closes",
            "death_gameover": "rm_0019: fatal pit fall -> obj_player_dead/obj_gameover -> death-triggered save",
            "save_write_verify": "save.vs + backups + settings written; verifier parses INI, checks structure and cross-compares bytes with wall-clock playtime cell masked",
        },
        "key_codes": {"PAGEUP": PGUP, "Z": Z, "ENTER": ENTER, "UP": UP, "DOWN": DOWN, "RIGHT": RIGHT,
                      "meaning": "GML virtual key codes"},
    }}
    for frame, ev in sorted(events.items()):
        suite[str(frame)] = ev

    with open(OUT, "w") as f:
        json.dump(suite, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"wrote {OUT}: {len(events)} frame entries, exit frame {EXIT_FRAME}")


if __name__ == "__main__":
    main()
