# VoidStrangerAnnotated — Design

Date: 2026-11-30. Status: design for owner approval.
Predecessor: VoidStrangerRecomp (completed; the decompilation/recompilation +
verification program). This document is the design for the SECOND project: an
annotated, tooled edition of Void Stranger.

## Intent and why

Fabrizio wants to actually experience everything Void Stranger offers — its
nested narratives, secret modes, and deep hidden systems — without grinding,
replaying, or losing time. He is busy; the game is extense and its secrets are
hard to even find. The product is a version of the game that is tooled,
annotated, and signaled so understanding and completion become reachable.

The experience he chose, in his words: **"A guided tour with the game as the
vehicle"**, with toggles for **"a director's-commentary experience"** and
**"a full-control exploration kit"**. Presentation: **ambient-native as much
as possible; overlay/explicit only when complexity makes ambient impossible.**

First feature to implement: **real save states** — emulator-style
save/restore/rewind so anything can be tried and retried freely. He explicitly
anticipates the game's hidden-save complexity as the hard part.

## What the game offers (research, complete)

Three catalogs produced 2026-11-30 (in VoidStrangerRecomp/out/, evidence-cited):

- recon-project-secrets-catalog.md — 11 modes, 7 narrative layers, 15 secret
  systems, 16 open questions, from the verification project's own corpus.
- recon-internet-secrets-catalog.md — community knowledge is mature (280-page
  wiki, 25+ Steam guides, speedrun scene, modding ecosystem). Documented player
  pain points: post-route "what do I do now" paralysis, invisible systems
  (Court trials, Justice counters, chest-tripling), no completion tracking,
  no-undo fatigue, NPC-missable anxiety, ending-taxonomy confusion.
- recon-code-secrets-catalog.md — 10,136 GML files / 661 rooms scanned;
  ds_player_info 23x4 grid decoded (~50 cells annotated); 8 ending codes;
  6-accusation demon-court ladder with exact thresholds; 12 floor-shape
  secret-exit glyphs + 13 na_secret routes; 7 title mural cheats. Central
  finding: cheats, hidden exits, brands, and lore drops share ONE language —
  112-bit floor-shape bitmaps; the dungeon is its own cheat-code manual.

These catalogs are the seed of the annotation database (P3). They are working
inputs, not shipped content.

## Approaches considered

- **A (CHOSEN, owner-approved): the butterscotch fork is the playing vehicle.**
  Mods/tooling live in the engine; annotations observe engine state. Save
  states feasible (spike: class (b) semantic snapshot + engine reconstruction,
  ~13-20 person-days VS-scoped; input-replay fallback already works at ~100x
  realtime). The differential gate proves this runtime behaviorally
  byte-identical for this game, and becomes the regression oracle for all
  future work.
- B (rejected): modded build in official GameMaker runtime. Fatal: native
  runtime heap is opaque; emulator-style save states effectively impossible;
  slow compile iteration. Kept only as a future portability target for pure
  content mods.
- C (rejected): companion app watching an unmodified game. Fatal: no save
  states, no ambient in-world effects, alt-tab experience.

Spike evidence: out/recon-harness-vehicle-spike.md (VoidStrangerRecomp).
Frontend fully intact (SDL2 keyboard/mouse/gamepad, fullscreen, letterbox
scaling, miniaudio seekable positions). Headless is a runtime flag doing 3
switchable things; verification harness cannot regress. Snapshot: all game
state hangs off the Runner object graph; scattered malloc + pervasive pointers
rule out raw dumps; semantic serializer + pointer fixup + cache rebuild; GPU
surface readback/upload and audio get/set primitives exist. Replay measured
~6,100 fps marginal / ~2,990 fps cold-start-inclusive (~100x realtime).

## Architecture (approach A, refined)

### Two layers, one binary

1. **Engine layer (C, in the butterscotch fork):** interactive frontend,
   save-state machinery, input recording, state inspection, toolkit UI
   (explicit overlays), and the ambient guidance renderer. The engine has full
   read access to all game state (instances, ds structures, globals, RNG,
   audio, surfaces) — annotations need NO game-bytecode modification to observe
   or signal.
2. **Content layer (data, in the new repo):** the annotation database —
   structured entries for secrets/modes/narrative layers with trigger
   predicates expressed against game state (room id, ds_player_info cells,
   globals, counters), guidance text, ambient signal definitions, and tour
   routing metadata.

**Refinement of the approved approach (builder-facing decision, flagged for
owner):** ambient annotations are implemented ENGINE-SIDE by default —
world-space rendering using the game's own donor sprites/textures, driven by
database predicates over live state. GML patching of data.win is reserved for
mods that genuinely must change game BEHAVIOR (none required for the guided
tour as designed). Rationale: zero bytecode modification means unannotated
gameplay is trivially identical (gate stays green by construction), iteration
is fast (no compile loop), and the annotation system is a pure observer +
renderer. The earlier "GML patches for ambient effects" idea is dropped in
favor of this; portability of pure-content mods to the official runtime remains
a future option, not a current mechanism.

### Presentation model

- **Ambient (default):** guidance rendered in game world-space using the
  game's own visual language — e.g. a faint glint sprite on a wall hiding a
  passage, a subtle motif near an NPC whose dialogue state changed, a gentle
  pulse on an unresolved interactable. Nothing breaks fiction.
- **Explicit overlay (on demand / when ambient impossible):** toolkit UI —
  markers, text annotations, room map, completion tracker, state inspector,
  save-state menu, commentary panel. Toggled per-layer: guided-tour signals,
  director's commentary, exploration kit.
- The three experience modes are independent toggles over one runtime:
  guided tour (ambient signals + routing), commentary (explicit narrative/
  mechanics explanation), exploration kit (full control: teleport, flags,
  force events, rewind).

### Save states (first feature)

Hybrid design, two stages:

- **Stage 1 — replay-based save states (works today, ship first):** a save
  state = (boot artifact reference, input log prefix, sandboxed file-state
  snapshot). Restore = fast headless replay of the prefix (~100x realtime:
  5 min of play restores in ~3 s) then hand control back. Input recording must
  be extended from keyboard-only to ALL devices (mouse + gamepad) — VS uses
  them; spike flagged this.
- **Stage 2 — semantic memory snapshots (the real emulator feel):** serialize
  the Runner state graph (instances, ds pools, globals, alarms, RNG), rebuild
  derived caches, restore GPU surfaces via readback/upload, restore audio
  track+position. Instant restore. Hybrid with replay tail for cheap
  intermediate states.

**Binding correctness requirement:** snapshot -> restore -> continue must
produce byte-identical state dumps AND pixels vs an uninterrupted run, proven
with the existing differential gate machinery. Save states are not "done"
until this oracle passes across a representative state corpus (title, mid-room,
mid-dialogue, mid-battle, court, post-death, mode transitions).

**The hidden-saves problem (owner-anticipated, load-bearing):** the game writes
save.vs / settings.vs / backup rotations DURING play, and boot-lineage counters
(accusations, playtime integrators) live in those files. A save state MUST
capture filesystem side-effects, not just memory. Design: each play session
runs against a SANDBOXED save directory; a save state includes the full
sandbox file-state; restore restores files atomically with memory. The game's
own save system keeps working untouched inside the sandbox. Wall-clock policy:
snapshot pins the game's time sources (deltaTime proven non-load-bearing by the
gate; os-time usages inventoried and pinned/recorded) so restore cannot drift
time-gated logic.

### Regression oracle

- Unannotated mode: existing differential.sh + ide_diff stay green for every
  engine change (annotations disabled = pure vanilla simulation).
- Annotation mode: sim-state identity must hold with annotations ENABLED
  (rendering-only additions); pixel stage runs in a separate annotation-aware
  config. A tamper-style test proves signals fire exactly when predicates hold.
- Save-state oracle as above.

## Repo structure (new repo)

`~/src/VoidStrangerAnnotated` (name is my call, correctable), private on
fabzter GitHub, same hygiene as predecessor (no game content committed):

- `engine/` — git submodule -> fabzter/butterscotch-voidstranger-harness
  (branch vs-harness). Engine development happens in the fork repo; this repo
  pins commits. Keeps engine history clean and the verification harness
  (VoidStrangerRecomp) as the independent oracle rig.
- `annotations/` — the database (YAML/JSON), schema, curation tooling,
  predicate evaluator tests.
- `tools/` — build orchestration, session/sandbox management, annotation
  authoring/preview tools, gate integration wrappers.
- `docs/` — design, runbooks, the experience guide.
- `original/` (gitignored) — user's legal game copy, same SHA256SUMS convention.
- Verification harness referenced from VoidStrangerRecomp (path or submodule;
  builder decides) — never duplicated.

## Goals

1. Real save states: quicksave/quickload, multiple slots, rewind; perfect
   restore proven by oracle; hidden file-state handled.
2. Guided tour: never stuck on "what do I do now" — ambient signals + a curated
   macro-progression route planner (flag/counter dependency graph, canonical-
   narrative-first, sequence-break hints as commentary; NOT a puzzle solver).
3. Director's commentary: toggleable explicit layer explaining narrative
   nesting, mechanics, and what-if as they happen.
4. Exploration kit: teleport, mode/flag toggles, force rare events, live state
   inspector, completion tracker. Completion = union-of-experiences ledger
   across branches (forced events marked), scope = everything documented, phased
   core-spine-first.
5. Ambient-native presentation wherever feasible; explicit only when needed.
6. Unannotated gameplay provably identical to the verified baseline runtime at
   all times (pinned-baseline dual-binary engine-regression gate).
7. Save-state meta-visibility: invisible only. *(Amended 2026-12-04: the
   original invisible-vs-authentic toggle was withdrawn by the owner — P1b
   §15 D6; authentic dropped.)*
8. Union-of-experiences completion ledger persisting across rewind branches.

## Non-goals / anti-goals

- No redistribution of game assets, ever (same hygiene as predecessor).
- No modification of unannotated gameplay behavior — a "working" feature that
  changes vanilla sim is a failure even if it looks right.
- Not a general-purpose GameMaker engine product; VS-scoped.
- No online/multiplayer/Steam integration; no achievement spoofing.
- Not a walkthrough that plays the game for you by default — the tour guides,
  the player still plays (full-control is an explicit opt-in layer).
- No commitment to Windows/Linux in this project (P5 of predecessor remains
  hardware-future; engine is portable but unverified there).

## Constraints

- macOS arm64 first; user owns the game; donor artifacts local-only.
- Engine changes must keep the predecessor's zero-mask differential gate green.
- Busy owner: minimize time-to-experience; every feature should reduce
  wandering/replay, not add management overhead.
- Iteration speed matters: engine-side annotation rendering avoids the
  90-180 s compile loop entirely.

## Phased build order (owner: save states first)

- **P0 — vehicle bootstrap (~2-3 d):** new repo + submodule pin; interactive
  windowed play session with all-device input capture; pacing/audio sanity;
  sandboxed save dir. Human playtest pass for feel (the gate does not cover
  presentation polish).
- **P1a — replay save states (~3-5 d):** quicksave/quickload slots, rewind,
  sandbox file-state capture, all-device input recording, restore-time UX
  (progress feedback during ~3 s replays). Oracle corpus green.
- **P1b — semantic snapshots (~2-3 wk):** the serializer + reconstruction;
  instant restore; hybrid tails. Oracle corpus green incl. audio/surfaces.
- **P2 — toolkit foundation (~1 wk):** state inspector, room map + teleport,
  flag/mode toggles, exploration-kit skeleton UI.
- **P3 — annotation database + curation (~1-2 wk, ongoing):** schema +
  predicate language; curate the three catalogs into entries with evidence;
  authoring/preview tooling; tour routing metadata.
- **P4 — ambient guided tour (~1-2 wk):** world-space signal renderer using
  donor sprites; predicate-driven glints/motifs; route planner surface
  (ambient-first, explicit fallback).
- **P5 — commentary layer (~1 wk):** explicit toggleable panel; narrative-layer
  awareness; what-if annotations.
- **P6 — completion + polish (~1 wk):** tracker, ending taxonomy, missable
  alerts, kit completeness.

Sizes are estimates for planning, not commitments; P1b is the dominant risk
(spikes enumerated: ~150-field Runner reconstruction, derived caches,
wall-clock/INI/audio-time policies).

## Builder-check resolutions (2026-11-30)

A fresh builder reviewed this design and raised seven plan-blocking questions.
Four are settled here as builder calls; three are owner decisions (open, below).

### Settled (my calls)

- **Time model (record + virtualize, not pin).** The reviewer correctly notes
  `delta_time` IS load-bearing beyond the exercised suite (rhythm arrows,
  real-time waits, credit/song timers, the orb minigame's "stand still 6 real
  seconds", counters). Resolution: capture records the actual per-frame time
  environment (deltaTime sequence, os-time reads, audio positions) into the
  session log; replay feeds it back exactly (byte-exact by construction); after
  restore the game's virtual clock resumes from the snapshot's time base so
  perceived time is continuous across branches. Pinning is rejected — it would
  alter donor behavior, violating the anti-goal. The oracle's honest claim is
  "restore reproduces the exact state at the save point," not "the entire future
  is identical"; post-restore live-time divergence is the save-state branch
  semantics (see owner Q-A/Q-C).
- **Identity reference = pinned baseline Butterscotch binary + dual-binary
  engine-regression gate.** The artifact-vs-artifact gates share one mutable
  binary and cannot catch engine regressions. Resolution: pin the verified fork
  commit as the baseline; add a gate running baseline-binary vs modified-binary
  on the SAME original data.win (state dumps + pixels). The claim is sharpened
  to "unannotated gameplay provably identical to the verified baseline runtime."
  Official-runtime fidelity is explicitly NOT the bar (approach A; the fork is
  the vehicle) — consistent with the predecessor's shared-harness non-goal.
- **Stage-1 restore is a functional interim, not seamless.** Pure replay cannot
  yet hand control back in-process (headless boot selects noop audio + hidden
  window at startup); measured 5-min restore is ~7 s incl. cold start, not ~3 s.
  Resolution: P1a ships quicksave/quickload/rewind with honest UX (progress
  feedback, best-effort audio, process relaunch acceptable), explicitly labeled
  interim. The seamless instant "emulator feel" is P1b (semantic snapshots +
  audio/surface reconstruction). Owner may pull P1b forward if interim roughness
  is unacceptable.
- **Route planner = macro-progression dependency graph, not a puzzle solver.**
  "Knows what is reachable" means which modes/secrets/endings are unlocked by
  flags/counters — a curated graph with suggested order, canonical-narrative-
  first, optional sequence-break hints surfaced as commentary. Room-level
  sokoban reachability / brand-carveability reasoning is OUT of scope (that is a
  solver, a different product). Fits the 1-2 wk routing phase.

### Owner decisions (ratified 2026-11-30)

- **Q-A. Meta-system visibility = TOGGLE.** Invisible by default: the tool
  forges consistent file/time lineage so the game never notices a rewind and
  the demon court stays quiet — try anything freely. An explicit "authentic
  mode" lets the game detect and react (court judgment on save-scumming) when
  the owner wants that experience. The conflict becomes a feature.
  **AMENDED 2026-12-04 (owner, P1b §15 D6): `authentic` mode DROPPED.**
  Invisible is the only mode. Owner: "no, I don't want it, let's drop it" —
  he expects save states to be undetected by the demon court, which is exactly
  invisible semantics. The toggle commitment is withdrawn; the dual-store
  lineage overlay is not implemented. See P1b spec §10/§15 D6.
- **Q-C. Completion tracking = UNION-OF-EXPERIENCES LEDGER.** A persistent
  external record of everything witnessed across all save-state branches;
  rewinding past an ending does not erase credit for having seen it. Kit-forced
  events count as experienced but are marked distinctly ("forced" vs "earned")
  so the ledger is honest about how each was reached. This shapes the save-state
  data model and the completion database, not just P6 UI.
- **Q-B. Completion scope = EVERYTHING DOCUMENTED, PHASED.** Core spine first
  (128 mementos + final memory + all endings + main secret modes: voider,
  endless, demon court, dreams), then the deep cuts as the annotation database
  grows: 0stRanger shmup, Cif's Challenge, brand chambers, White Void
  save-deleting ending, sound-test codes, secret fruits, dev room, EX social
  pixels, the intentionally-impossible ending. Special cases get explicit
  handling, never silent skips: save-deleting endings (sandbox protects the
  real save; the event is witnessed and logged), deliberate crashes, socially
  gated content (documented as unreachable-solo, kit-assisted), kit-assisted
  completion (marked forced).

## What's left to the builder

- Exact snapshot wire format and pointer-fixup strategy.
- Predicate language concrete syntax (must express room/ds-cell/global/counter
  conditions; keep it data, not code).
- UI toolkit rendering approach inside the engine (immediate-mode overlay vs
  retained; builder picks, must not perturb sim).
- Submodule vs path reference for the verification harness.
- Annotation curation workflow details (human-reviewable, evidence-linked).
- Repo name (proposed VoidStrangerAnnotated; owner may rename).
