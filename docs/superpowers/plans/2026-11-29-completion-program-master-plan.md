# VoidStrangerRecomp Completion Program — Master Plan

Date: 2026-11-29. Status: APPROVED (approach ratified by owner in conversation;
phase order + asset-level audio methodology confirmed).

## Intent

Take the project from "macOS recompilation proven behaviorally identical" to
"finished": verification depth across the whole game and all output dimensions,
plus multiplatform build readiness so that future cross-platform verification is
a weekend, not a project.

## Global constraints (verbatim, binding on all phases)

1. **No copyrighted content in the repo** — original/, decompiled/, tree/, spikes/,
   out/, yyp/ stay gitignored forever. Tools and docs only.
2. **tree/ is the source of truth** — both rebuild paths (donor+patch data.win,
   yypgen IDE compile) consume it; neither compiler is the truth.
3. **Verification compares behavior, not vibes** — every claim needs a gate with a
   PASS/FAIL exit code, artifacts preserved under out/, and a documented schema.
4. **Fidelity preservation** — a verification addition must never require game-logic
   changes in tree/. Instrumentation is harness-side or temporary-and-reverted.
5. **Empirical window discipline** (from F3): every new input-suite window is
   empirically proven against original/data.win before finalizing — state
   transitions observed, not assumed.
6. Commits under faboster@gmail.com, plain git path-scoped commits (eval commit
   namespace broken in this repo). Compiles always backgrounded with absolute
   --work paths.

## Phase overview

| Phase | Name | Milestone (testable gate) | De-risks |
|---|---|---|---|
| 1 | Coverage depth | differential + ide_diff PASS with suite exercising mid/late-game mechanics: boss encounters, late items, endings, cutscenes, shop/NPC systems — target ≥2× frame count, ≥5 new mechanic families | Late-game regressions currently invisible |
| 2 | Pixel verification | ide_diff additionally compares rendered frames: perceptual-diff harness in butterscotch with documented tolerance, baseline corpus pinned, tamper test proven | Metal/DX shader differences, texture layout, blend modes — invisible to state diff |
| 3 | Audio verification | asset-level audio gate PASS: every sound asset's source bytes traced through both rebuild paths; uncompressed-repack regression fixed or documented with hard numbers | Sound silently wrong/missing in artifact; 1.2GB memory/disk regression |
| 4 | Multiplatform readiness | yypgen generation platform-clean: options_{windows,linux}.yy generated correctly, macOS assumptions isolated behind platform layer, cross-compile architecture documented, validation tests prove .yyp well-formedness per platform without needing the hosts | Future ports blocked on generation hygiene |
| 5 | Multiplatform verification | [FUTURE — requires Windows/Linux hosts or VMs] compile+verify on ≥1 non-macOS target | Actual portability |

## Dependency graph

```
P1 coverage ──┐
              ├─> P2 pixel (needs deep coverage to render-verify meaningful content)
P1 ──────────>│
              └─> P3 audio (independent of P2, parallelizable)
P4 readiness ── independent, parallelizable with everything
P5 ────────── requires P4 + hardware
```

P1 first (methodology proven in F3, cheapest, feeds P2). P4 can start in parallel
at any time — disjoint file ownership (yypgen generation vs verify harness).

## Phase 1 — coverage depth: scope notes

Methodology is proven (F3): author input windows empirically, verify each against
original/data.win before finalizing, extend generate_playback_suite.py (canonical
source), regenerate playback_suite.json, run both gates.

Open questions to settle in the phase spec:
- Which late-game systems exist? (needs decompiled-GML recon: endings, bosses,
  shops, key items, secret rooms — a coverage inventory document first)
- Frame budget growth vs gate runtime (currently 7101 frames / ~12s playback —
  plenty of headroom; parallel playback already implemented)
- Multi-suite architecture: single long timeline vs multiple independent runs —
  playback_diff currently drives one suite; extending to N runs may precede content

## Phase 2 — pixel verification: scope notes

Butterscotch harness extension: render-frame capture at pinned frames, write PNGs,
perceptual compare (not byte compare — GPU nondeterminism exists even same-machine).
Open questions: capture mechanism inside butterscotch (readback after present?),
tolerance calibration, Metal-vs-software rendering equivalence on the harness,
which frames to pin (derived from P1 coverage inventory).

## Phase 3 — audio verification: scope notes

Asset-level methodology (ratified): prove every sound asset's source bytes flow
through rebuild chains correctly. Byte-compare inputs vs extraction, structural
metadata compare, audiogroup membership + ordering compare. Then fix or document
the uncompressed-repack regression with hard numbers (decode AGRP format enough to
repack compressed, or document why not). Runtime playback decode explicitly OUT of
scope unless asset-level proves insufficient.

## Phase 4 — multiplatform readiness: scope notes

Audit: grep generation for macOS-specific assumptions (options_mac.yy hardcoding,
ad-hoc signing, .app packaging, path assumptions). Produce options_windows.yy /
options_linux.yy generation. Split build_app.py stages behind a platform layer so
compile+package are macOS-only but generation is platform-agnostic. Validation:
tests prove generated .yyp well-formedness for each platform target (schema-level,
no host needed). Document future compile-host requirements (Igor on Windows/Linux,
runtime availability, what changes).

## Phase 5 — multiplatform verification: future

Gated on hardware/VM access. Phase 4 makes this: install GM IDE + runtime on host,
clone repo, copy original/, run build_app with platform flag, run bootcheck +
playback gates. Write the runbook in P4; execute when hardware exists.

## Amendments

**2026-11-30 — P4 COMPLETE** (all workstreams, regression gates green: boot +
differential + ide_diff on the refactored pipeline; first build carrying the
donor-extracted real game icon). P5 is now purely host-access-gated; the seven
probe-required unknowns are enumerated in docs/yypgen.md.

**2026-11-30 — PROGRAM COMPLETE**: deathwrite chain restored death-triggered
scr_savegame coverage (terminal death in rm_0019, obj_gameover sustained,
mid-run save proven temporally, limbo continue-path differentially verified).
Final gates: differential PASS 185s + ide_diff PASS 56s, both chains green,
13/13 pixel frames byte-identical. All executable scope done; P5 hardware
verification explicitly out of scope per owner. Findings exported to the
gamemaker-datawin-decompile-pipeline skill (§6d defects, §10 methodology) +
docs/yypgen.md case file + docs/verification-loop.md methodology.

**2026-11-30 — P1.5 COMPLETE + generation-pipeline bug sweep**: demon-court
verified end-to-end via multi-boot chaining; equipment items (memory/wings/
sword) verified in-suite; structural save masking replaces hex anchoring.
The deep coverage surfaced and fixed THREE genuine generation bugs:
(1) sprite collisionKind inversion — invisible walls silently non-colliding
in every IDE artifact; (2) interpolate-pixels regression — bilinear instead
of donor nearest-neighbor; (3) tileset texture-binding null — literal
output_tileset.png required by GMAssetCompiler, never emitted, tile layers
invisible in every IDE artifact ever built. Final ide_diff: behaviorally
identical AND 13/13 pixel frames byte-identical. The verification architecture
paid for itself exactly as designed.

**2026-11-30 — P2 COMPLETE**: pixel verification operational + tamper-proven.
Rasterization bit-deterministic (zero self-noise across 8.7M pixels); 13 pinned
capture frames compare byte-identical on correct rebuilds; atlas-corruption
tamper invisible to every behavioral stage fires the pixel stage surgically.
Custom shaders are IN scope (butterscotch implements them end-to-end) — the
documented residual blind spot is shared-harness renderer bugs, inherent to
single-oracle design.

**2026-11-30 — P1 COMPLETE**: differential PASS + ide_diff playback PASS +
audio PASS_WITH_WAIVERS on the fixed-generation compile. Coverage depth
milestone achieved.

**2026-11-30 late — P1 content complete, differential gate PASS** on the
extended suite (exit frame 12345 vs 7101): nun dialogue, glass hazards, nm
enemies, memories album, dream-III battle with damage verified, death tail
relocated before battle (voider-makes-falls-non-lethal discovery). Two
harness-weather fixes landed at source: atomic unified logging in the fork
(stdout/stderr fusion was fusing transition lines) and delta_time wall-clock
scoping in dump normalization. P2 pixel verification unblocked.

**2026-11-30 — P3 COMPLETE**: 325/325 sound assets byte-verified on all three
paths. The uncompressed-repack regression is FIXED at generation time
(sounds.py donor-authored config injection): music .dat 1264MB→167MB
byte-identical to donor, stereo sfx downmix eliminated. One honest waiver
class: 210 vestigial SOND file-string provenance names, impossible by
construction with payloads byte-exact — PASS_WITH_WAIVERS is the compiled-path
verdict vocabulary.

**2026-11-30 — P1 scope amendments from T0 probes** (out/phase1-probes-report.md):
- PGUP floor-skip chains at 1 FRAME PER ROOM (raw injection, no edge filter) —
  the entire 661-room order is reachable for ~N+10 frames. All cascade-cost
  assumptions in the phase-1 inventory are obsolete; windows are authored as
  cheap independent cascades.
- W1 mimic-dialogue INFEASIBLE fresh-boot (Create gates on postgame state) —
  replaced by nun-dialogue rm_0027 (probe-verified end-to-end).
- W8 demon-court INFEASIBLE single-run: the continue path sets global.voider
  which poisons all accusations; requires multi-boot save-state chaining —
  deferred to phase 1.5 harness-assisted design (not in the completion-critical
  path).
- W7 dream-battle probe-verified FEASIBLE AND CHEAP: rm_dreamIII_003 self-boots
  on skip, full battle loop verified (menu-Z attack, pl_hp damage).

## Risk register (priority order)

1. Late-game content requires scripted puzzle-solving inputs that are
   combinatorially hard to author blindly — mitigated by PGUP-skip hybrid design
   (skip to target floor, then real input) and the empirically-verified methodology
2. Pixel comparison tolerance calibration may be genuinely hard (GPU nondeterminism)
   — spike early in P2 before committing to the harness design
3. AGRP compressed format may be undocumented — P3 has a documented-fallback escape
4. Windows/Linux GameMaker licensing/IDE availability unknowns — P4 documents,
   P5 absorbs

## Execution conventions

- Each phase: spec → settle questions one at a time → subplan → subagent-driven
  execution with per-task verification + scoped re-reviews (the discipline that
  worked through phase3-yyp).
- Progress ledger per phase in .superpowers/sdd/<date>-<phase>/progress.md.
- This document updates as phases settle; amendments recorded with rationale.
