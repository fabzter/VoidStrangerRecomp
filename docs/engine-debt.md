# Engine debt register — butterscotch (VoidStranger lanes)

Pre-existing engine defects surfaced by SDD reviews, accepted for merge, tracked here so they are not silently carried forward.

## ED-1: Nested-dispatch shared-scratch hazard in Runner_executeEventForAll

- **Filed:** 2026-12-07, from the P1b Phase 1 final whole-branch review (p1b-phase1-final-review).
- **Where:** `engine/src/runner.c:452-493` (shared `eventDispatchInstances` scratch), nested-dispatch entry points `runner.c:510` / `:516` (event code writing `lives = 0` / `health = 0` re-enters `Runner_executeEventForAll` from within a running outer dispatch).
- **Defect:** the nested call truncates and repopulates the SHARED scratch, corrupting the outer iteration's instance list; if the nested `arrsetlen` grows beyond capacity it can realloc and leave the outer frame's local `scratch` pointer dangling (use-after-free). The engine's authors knew nesting happens — `instanceSnapshots` (runner.h:717) is explicitly LIFO nesting-safe, unlike this scratch.
- **Provenance:** predates the P1b branch byte-for-byte; neither introduced nor worsened by the Phase-1 end-of-dispatch truncation change (T4b review verified behavior-neutrality in all scenarios including nesting).
- **Why accepted for the serializer merge:** capture occurs after dispatch with quiescence checks; the regression gate (21 room transitions, 7/7 pinned frames) is green. It is an event-dispatch correctness hazard independent of save-state work.
- **Suggested fix shape:** per-dispatch-frame scratch (LIFO stack like instanceSnapshots) or snapshot-the-list-per-call; add a nested-dispatch regression (event code that zeroes lives/health mid-dispatch over a multi-instance population).
- **Status:** OPEN — route to engine maintenance (not Phase 2 scope).
