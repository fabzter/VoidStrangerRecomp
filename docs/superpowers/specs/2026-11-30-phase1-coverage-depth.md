# Phase 1 — Coverage Depth Spec

Date: 2026-11-30. Status: executing. Inventory: out/coverage-inventory.md
(recon) + empirical corrections resolved 2026-11-30 (this document supersedes
the inventory's guessed targets wherever they conflict).

## Intent

Extend the behavioral verification suite into mid-game mechanics so the
differential + ide_diff gates prove coverage of: enemy variety, NPC dialogue,
glass-hazard floors, demon-court death-cycle, turn-based battles, tokens/jewels,
pause-equipment screen. Every new window empirically verified against
original/data.win before finalizing (F3 discipline — binding constraint 5).

## Ground truth corrections (empirical probes, 2026-11-30)

1. PGUP floor-skip is harness-injected `room_goto_next()`, NOT a game feature —
  no prerequisites gate it, but natural-descent triggers do NOT fire on skip.
2. rm_0001 ALREADY has enemy_co, rm_0004 cs, rm_0005 cc+cl+cs, rm_0006 cg,
   rm_0007 cm — the current suite already exercises 5 enemy families
   incidentally; what remains uncovered: ch (first rm_0077/0101), nm/nm_b
   (rm_0095+), cb/cf/cr/ct/cv/tan/bee/invisiblemon (later).
3. obj_npc_mimic sits in rm_0008 — already inside the suite path; interacting
   with it is the cheapest possible dialogue window.
4. obj_glassfloor first appears rm_0031 (idx 34), NOT rm_0030.
5. obj_bombfloor first appears rm_0183 — mid-late game, expensive cascade.
6. obj_npc_ykko is in rest areas rm_rest_area_2 (idx 58) + _3 + _4, and in
   rm_mon_015. rm_rest_area (idx 30) has NO NPC objects.
7. rm_dreamIII_003 (idx 319) is SELF-CONTAINED — only obj_dreamIII_battle.
   rm_dreamI_battle idx 313. Both far beyond rest-area dream gates; whether
   battle objects self-boot on harness skip is an empirical probe (task T0).
8. rm_0002's obj_npc_mon self-destructs below 3 locusts — Mon dialogue is
   acquisition-gated, excluded from phase 1.

## Scope — the eight windows (priority order)

| # | Window | Target | Entry cost | Coverage proof |
|---|---|---|---|---|
| W1 | mimic-dialogue | rm_0008 (idx 12, IN suite already) | ~100 frames | pstate.bouldertalk enter/exit, textbox page advance, npc counters |
| W2 | glass-hazard | rm_0031/rm_0032 (idx 34/35) | +12 PGUPs past rm_0019 | glassfloor collapse states, pit creation, fall death |
| W3 | nun-dialogue | rm_0027 (idx 29) | on W2's cascade path | real NPC dialogue (not mimic), portrait/voice |
| W4 | enemy-nm band | rm_0095 (idx 94) or rm_0100 | longer cascade | nm/nm_b ostate cycles, activation behavior |
| W5 | pause-equipment | rm_0019 revisit | ~50 frames | equipment page render, locked entries, cursor nav |
| W6 | tokens/jewels | opportunistic inside W2/W4 floors | ~0 | ds_tokens/ds_jewels writes if present on those floors |
| W7 | dream-battle | rm_dreamI_battle (313) or rm_dreamIII_003 (319) | probe-dependent | battlestate transitions, menu nav, hp changes |
| W8 | demon-court | rm_0019 death loop | many frames/cycle | obj_demoncourt spawn, accusation counters |

### Explicit non-goals for phase 1
- Merchant Mon shop (locust-count gated), secret rooms/equipment chests
  (hidden entrances), endings/voidrod (completion-gated), endless/DIS/stg
  meta-modes. Bomb floors (rm_0183) deferred to a phase-1.5 only if W1-W8
  land cleanly — the cascade cost is real but not prohibitive.

## Execution architecture

T0. **Probe tasks first** (empirical, small): (a) does rm_dreamIII_003 battle
self-boot on harness skip? (b) does mimic/nun dialogue trigger via face+Z?
(c) measure demon-court death-cycle cost in frames. Each probe = suite draft +
original-side playback + state inspection. Probes decide window inclusion.
T1. Extend generate_playback_suite.py with verified windows one at a time —
each window authored, original-verified, then committed before the next.
T2. Regenerate playback_suite.json, run differential gate (butterscotch both
sides), then ide_diff vs fresh compile. Gates must PASS with zero new masks —
masks only with documented justification (the discipline from F3).
T3. Update docs: verification-loop.md coverage section, suite docs.

## Budget reality

Current suite 7101 frames ≈ 12s playback/side. Frame cost estimates: W1+W5
cheap (~300 frames), W2+W3 (~1200 with cascade), W4 (~3000 with cascade),
W7 probe-dependent, W8 expensive (death cycles ×N). Total worst case ~3×
current — still ~40s/side, acceptable. Parallel playback already exists.

## Acceptance

differential + ide_diff PASS on the extended suite; coverage doc updated with
per-family evidence; zero undocumented masks; each window's state transitions
proven in the ORIGINAL-side capture (not assumed).
