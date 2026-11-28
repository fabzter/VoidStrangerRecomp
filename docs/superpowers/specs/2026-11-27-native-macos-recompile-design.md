# Void Stranger — Native macOS Recompilation: Design

Date: 2026-11-27. Status: **APPROVED by user 2026-11-27**.
Evidence base: `docs/decompilation-report.md`, `docs/lifecycle-and-dependencies.md`,
`docs/enum-analysis.md`, `docs/spike-results.md` — all verified against the shipped game.

## Intent and why

Turn the legally-owned Windows build of Void Stranger 1.1.3 into a **natively-compiled macOS
arm64 application**, via complete decompilation — already done — and reconstruction into an
editable source tree. The point is not just playing it: the tree becomes the platform for
**future QoL mods and changes**, which demands real source-level editability, a fast
build-test loop, and behavioral fidelity to the original.

## Goals

1. `Void Stranger.app` — native arm64, running at fidelity indistinguishable from the Windows
   original in normal gameplay (boot → menus → dungeon play → saving → endings).
2. A canonical editable source tree in this repo where code, rooms, sprites, sounds, text,
   and tile data are all directly modifiable as files.
3. A fast, scripted verification loop: build → run headless → compare against reference,
   gateable in CI-style checks.
4. Modding infrastructure: asset indices resolved to names, enums renamed, text database
   decoded/editable — the QoL groundwork.

## Non-goals

- Redistribution of anything copyrighted (game assets, YoYo runner). Everything copyrighted
  stays gitignored and local; the repo carries tooling, docs, and our own code only.
- Engine perfection beyond what Void Stranger uses (277 engine functions + the fork delta).
- Cross-platform beyond macOS arm64 (though nothing should preclude it).
- Save-file compatibility with the Steam Windows install (nice-to-have, not a gate).

## Anti-goals (failure even if it technically runs)

- Music looping / palette / surface artifacts that make it feel wrong.
- A source tree that can't actually round-trip (edit → rebuild → run must work for every
  asset class, or modding is fiction).
- Save corruption — `ds_map_secure_save` timing around `game_end` is a documented trap.

## Approaches considered

**A — reconstruct .yyp → compile with GameMaker IDE** (free tier, macOS arm64 export incl.
real YYC clang compile). Best modding UX (visual IDE, debugger), truest "recompilation".
Cost: the .yyp must be completed past SplitGM's 60% scaffold — tilesets, fonts, shaders,
tile layers, extension are unrepresented anywhere in existing tooling; we build the
injection. Plus an iterative repair loop.

**B — editable source → rebuild data.win ourselves → clean-room runtime** (gmrunner /
Butterscotch fork). Fully open stack, playable soonest (runtimes already run the game
zero-error), but modding is text-file-only and future fidelity fixes are ours.

**C — official YoYo runner as oracle.** Never a product (licensing), but a reference.
Currently blocked by a macOS-26 GL-on-Metal incompatibility at first shader compile;
cheap untested escape hatches remain (2024.13.x runtime, LaunchServices boot).

**Decision (user-approved 2026-11-27): A as the target, with B's infrastructure built
first as the shared foundation.** The editable source tree + verification loop comes first
(day-one testability on Butterscotch); the same tree then feeds the .yyp completion into
the IDE. If IDE compilation stalls, B is a working fallback, not sunk cost.

## Architecture

```
original/ (pristine, gitignored)            spikes/ (gitignored)
      │                                        ├─ butterscotch+fork ──► differential oracle
      ▼                                        └─ gmrunner ──► room-sweep smoke rig
decompiled/ (extraction artifacts, gitignored)
      │
      ▼  [Phase 1: tree builder — custom tooling, ours]
src/  THE CANONICAL EDITABLE TREE (committed? see Open Questions)
      ├─ gml/           objects+events (enum-renamed, asset names resolved)
      ├─ rooms/         per-room data incl. full tile layers
      ├─ sprites/ fonts/ tilesets/ shaders/ sounds/ strings/ textdb/
      └─ project.meta   asset order, texture groups, gen8 config
      │
      ├──► [Phase 2: data.win builder] ──► data.win' ──► Butterscotch/gmrunner ──► verification loop
      │
      └──► [Phase 3: yyp completer] ──► void_stranger.yyp ──► GameMaker IDE compile ──► .app
```

Key architectural bets:
- **The tree is the product.** Both compilers consume it; neither is the source of truth.
- **SplitGM.Core is reference code, not a writer library** (grilled: its .yy emission is
  inline in `GameProjectSession.Reconstruction.cs` — no separable serialization layer).
  We reuse its format knowledge and repair logic as a reference, but the .yy injection for
  tilesets/fonts/shaders/tile-layers is new code regardless — it's the project's critical-path
  tooling investment.
- **Verification is differential**: same input scripts played through Butterscotch on original
  vs rebuilt data.win; frame dumps + state inspection; later vs the IDE build itself.

## Phases

**Phase 0 — Decompilation** ✅ DONE (this repo: extraction, metadata, enum analysis,
textdb decode, spikes).

**Phase 0.5 — Host viability gate [NEW, from builder check].** Before any .yyp tooling
investment, prove that a MODERN GameMaker runtime export renders on this macOS 26 host
(YoYo still renders GL-on-Metal; the 2023-era oracle runner dies at first shader compile —
if modern builds die too, approach A inverts and B becomes the product, not the fallback).
Test method: run an existing 2024+ GMS2-built macOS game, zero IDE install required.
**RESULT 2026-11-27: PASSED — GO.** Modern runtime graphics healthy on this host across two
generations; see docs/spike-results.md spike 4. Bonus: the 2023.6-generation runner boots Void
Stranger fully in-game — the whole-game oracle (spike 3's blocker) is thereby solved, upgrading
Phase 4 Tier C/B comparison quality. Phases 1-2 proceed regardless since both paths need them.

**Phase 1 — Canonical source tree.** Tree layout + builder tooling that assembles it from
`decompiled/`. Includes semantic enrichment: UnknownEnum renaming per `enum-analysis.md`,
numeric asset index → name resolution (conservative, reversible), scrScript(N) annotation.
Milestone: tree exists, fully represents the game, documentation for editing it.

**Phase 2 — data.win round-trip + verification loop.** Explicitly a **donor+patch** build
(builder-check resolved): load original data.win as base, replace/insert assets and recompile
GML, write data.win'. Full binary synthesis from scratch (texture repacking, chunk-order
reconstruction) is explicitly OUT of scope — UTMT handles serialization of modified donors.
**Milestone 0 (compile feasibility spike, NEW):** round-trip ALL 10,134 GML code entries
through decompile→Underanalyzer-compile and prove behavioral equivalence on a smoke suite
BEFORE designing the tree format around it — Underanalyzer is community-proven for small
mod patches, never for a 10k-entry/219k-LOC corpus; if it breaks, the tree format must
carry bytecode-preserving fast paths for unmodified entries. Build data.win' from the tree.
Verified mechanism (grilled 2026-11-27): UndertaleModLib has a production Compiler namespace
(CompileGroup/CodeImportGroup, Underanalyzer-based — the same compile path the UTMT GUI and
g3man mods use daily). Our builder: load original data.win as donor base in a .NET harness,
apply tree content programmatically (add/replace objects, rooms, sprites, sounds, GML —
recompiling all GML from source), write data.win'. Note UTMT's own `project build` is a
delta-patch-over-donor model too — this is the community-proven shape, not a compromise.
Proof: differential testing on Butterscotch/gmrunner — scripted inputs through original vs
rebuilt, frame/state comparison. Milestone: rebuilt-from-tree data.win plays identically
through the smoke sweep + input-playback suites. *This alone satisfies B as a fallback product.*

**Phase 3 — .yyp completion + GameMaker compile.** Extend SplitGM scaffold: inject tilesets,
fonts, shaders (GLSL_ES sources we have), the Steamworks extension asset (stubbed or real),
and — the critical piece — reconstruct room tile layers from our lossless room JSON.
Repair loop until the project compiles in GameMaker IDE. Export native arm64 `.app`
(VM first, YYC as the fidelity/perf endgame). Milestone: bootable self-compiled
`Void Stranger.app`.

**Phase 4 — Fidelity hardening.** Tiered, explicit (builder-check resolved — no fully
automated reference can exist for the IDE artifact since CrossOver randomize() is
nondeterministic and the oracle runner is GPU-blocked):
- **Tier A (automated, authoritative for logic):** differential input playback — original
  vs rebuilt data.win on Butterscotch (runner bugs cancel); gmrunner 661-room sweep.
- **Tier B (automated, IDE build):** the same input scripts replayed on the IDE-exported
  build where feasible; GML state-dump hooks diffed against the Butterscotch baseline.
- **Tier C (manual, checklist-defined):** side-by-side video capture vs CrossOver original
  over a DEFINED sweep: boot, menus, first 20 dungeon floors, one boss, save/load cycle,
  pause/map/inventory systems, music loop transitions. Ending coverage = opportunistic
  (forged saves at ending branches), NOT a playthrough gate.
Music loop points, surface/palette effects, performance measured in all tiers.
Milestone: Tier A zero-diff, Tier B zero-diff on covered state, Tier C no observable
difference on the checklist.
**Save-compat workstream (user-approved):** verify byte-exactness of secure-save format —
compare Butterscotch fork's ds_map_secure_save output against real YoYo output (captured
from CrossOver original); ensure rebuilt builds read existing Windows saves.

**Phase 5 — Modding infrastructure.** Editing docs, asset pipeline polish, QoL hooks.
Milestone: first real QoL mod built through the tree.

[HUMAN] steps: install GameMaker IDE + Xcode signing setup (free Apple Team ID) — needed
only at Phase 3 gate.

## Constraints

- Copyright: `original/`, `decompiled/`, `spikes/` stay gitignored forever. The canonical
  tree contains derived game content — same protection (private repo or local-only; see
  open question).
- YoYo licensing: free non-commercial tier covers a personal port; no distribution.
- macOS 26 host quirks already mapped (cert revocation, GL-on-Metal, exit-137 harness kills).

## User decisions (2026-11-27, approval gate)

1. **GameMaker IDE**: APPROVED — user installs GameMaker free tier + Xcode signing when Phase 3
   arrives. IDE path is the target endgame, not optional.
2. **Save compatibility**: YES — byte-exact `ds_map_secure_save` reverse-engineering IS in scope.
   Added as a workstream spanning Phase 2 (verify Butterscotch fork's implementation byte-compat)
   and Phase 4 (validate real Windows save carry-over via CrossOver).
3. **Canonical tree location**: gitignored like decompiled/ — local-only, never committed.


## Grill log (omp-workflows, 2026-11-27)

1. **"SplitGM.Core is a reusable writer library"** — FALSE. No write-side serialization layer
   exists; .yy emission is inline in the reconstruction service. Resolution: corrected in
   architecture bets; injection tooling is new code either way. Impact: none on phase ordering;
   raises Phase 3 effort estimate honestly.
2. **"Tree → data.win compilation mechanism unspecified"** — RESOLVED. UndertaleModLib Compiler
   namespace (CompileGroup/CodeImportGroup) is the production compile path used by UTMT GUI
   code editor and g3man mods; compile correctness for GMS2.3+ features is empirically proven
   by Phase 2's round-trip differential test, which is precisely why Phase 2 precedes Phase 3.
3. **UTMT `project build` model** — it is donor+patch, not clean compile (loads original
   data.win, imports project tree into it). Resolution: accepted as the correct shape for
   Phase 2 (round-trip fidelity is the goal, and the donor IS our own legally-owned original);
   Phase 3's .yyp is the clean-source artifact for the IDE path.
4. **"Fidelity indistinguishable" is unmeasurable** — sharpened: fidelity is defined as passing
   the differential suites built in Phase 2/4 (gmrunner 661-room sweep, Butterscotch input
   playback with frame/state dumps, side-by-side capture comparison). Whatever those suites
   don't cover is declared a fidelity unknown, honestly tracked.

## Builder check resolutions (2026-11-27)

Builder check (independent subagent, evidence-verified) raised 4 questions. Resolutions:
1. **Modern-runtime viability on macOS 26** — plan-inverting risk, now gated as Phase 0.5;
   zero-cost test running before any .yyp tooling investment. Phases 1-2 unaffected either way.
2. **donor+patch vs synthesis** — donor+patch confirmed (was already implied by UTMT mechanism;
   now explicit). NEW compile-feasibility Milestone 0 added to Phase 2: Underanalyzer has never
   been validated on a 10k-entry corpus, and the tree format design depends on the outcome.
3. **fidelity operationalization** — Tier A/B/C structure added to Phase 4; ending coverage
   is opportunistic forged-save injection, not a playthrough requirement.
4. Open questions 2 (save compatibility) is genuinely plan-structural — stays for the user.
