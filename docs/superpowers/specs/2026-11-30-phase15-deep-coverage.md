# Phase 1.5 — Deep Coverage Spec (owner-ratified 2026-11-30)

Extends verification coverage to the two remaining mechanically significant
systems: demon-court death-cycle and equipment items (sword/wings/memory).

## WS1 — Demon court via multi-boot chaining

Ground truth (probe report out/phase1-probes-report.md + obj_player_Other_4 GML):
accusations fire only when global.voider==false AND counters exceed thresholds.
The continue path sets voider=true — single-session chaining impossible. But
counters persist in save.vs across boots, and [4,2]-family increments happen at
game quit. Design: MULTI-BOOT CHAIN — N sequential harness runs sharing one
--save-folder, each boot with its own input segment (boot→die→quit), final boot
triggers the court. Verification: both sides (orig/rebuilt) run identical chains;
comparison at each boot boundary AND final state.

Infrastructure design (worker-owned, additive):
- chain inputs as separate artifacts (chain-boot1.json etc. or one json with
  per-boot segments) in tools/verify/
- playback_diff multi-boot mode: sequential runs, shared save per SIDE
  (orig chain save dir separate from rebuilt chain save dir — never shared
  across sides!), per-boot comparison + final comparison
- gate integration additive at END; existing single-run path must not regress

Empirical unknowns to settle first: exact counter semantics ([4,2] increments
per quit per death? re-read obj_player_Other_4 + exit_game GML carefully),
minimum boots needed, whether court cutscene inputs are skippable dialogue,
what state proves court coverage (obj_demoncourt spawn, accusation value,
darkwall, conductor states baal/cifer/zero).

## WS2 — Equipment items via direct secret-room skips

KEY INSIGHT: secret rooms are IN the room order — rm_secret_001 idx301 (memory,
chest contents=4), rm_secret_003 idx303 (wings, contents=3), rm_secret_005
idx305 (sword, contents=2). PGUP skips directly inside; hidden entrances never
need solving. Chest opening is proven mechanics (rm_0010 pattern).

Window chain design (each empirically verified before inclusion):
1. secret-room chest opens → ds_equipment slot set, collect flag
   (ds_player_info[15,x]) — ONE room per item or all three in sequence
2. sword follow-up: walk into enemy with sword equipped → pstate.sword strike
   (not stunned). Careful: enemy_nm_b self-destructs if player has sword —
   pick a floor with a NON-nm enemy.
3. wings follow-up: step onto pit with wings → float instead of fall
   (obj_player Step 658/2255, float_state machine)
4. memory follow-up: step on obj_floor_memory tiles — first such floor needs
   pinning (grep tree/rooms; rm_e_023+ per inventory — check if earlier)
5. pause-equipment screen NOW meaningfully coverable: items owned, toggles
   work — extend or replace W5's empty-equipment documentation

Integration: these windows extend the main suite — WHERE in the timeline is a
design decision (after battle? before death tail? note voider=1 from the
battle affects fall lethality BUT wings-float is not a fall-death path; VERIFY
interactions empirically — e.g. does voider mode change wings behavior? does
equipment persist through deaths/room restarts? does the battle's voider=1
interfere with court-relevant state? — court is WS1's problem, but document
interactions).

## Binding constraints

- Every window empirically verified against original/data.win before inclusion
- Gate ends PASS (differential + ide_diff)
- zero undocumented masks
- death tail ordering constraint (voider) must not regress: re-verify gameover
  still achieved wherever the death sequence lands in the final timeline
- file ownership split for parallel execution:
  WS2 owns tools/verify/generate_playback_suite.py + playback_suite.json ONLY
  WS1 owns playback_diff.py + differential.sh additions + chain artifacts
  (no other shared files; both may add docs)
