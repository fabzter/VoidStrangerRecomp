# VoidStrangerAnnotated — P0 Vehicle + P1a Replay Save States — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the new VoidStrangerAnnotated repo and ship the first playable increment — Void Stranger running interactively in the butterscotch fork with working emulator-style quicksave / quickload / rewind via input-replay save states, proven byte-exact by a restore oracle.

**Architecture:** The butterscotch fork (C, SDL2) is the playing vehicle. Engine-side changes extend input recording to all devices, capture the per-frame time environment, and add an in-process fast-forward restore path. A Python session/sandbox layer in the new repo manages save slots, sandboxed save directories, and the restore oracle. Unannotated simulation stays provably identical to a pinned baseline binary via a dual-binary regression gate. No game-bytecode modification in this increment.

**Tech Stack:** C99 (butterscotch fork, CMake, SDL2, miniaudio/FMOD), Python 3 (session/sandbox/orchestration, pytest), bash (gates). macOS arm64.

**Spec:** `docs/superpowers/specs/2026-11-30-voidstranger-annotated-design.md` (in VoidStrangerRecomp; the plan argues from it — executors read both).

## Global Constraints

- macOS arm64 first; the user owns Void Stranger; donor artifacts (`original/`, `tree/`, `yyp/`, decompiled GML) are local-only and NEVER committed (same hygiene as VoidStrangerRecomp).
- Engine build: `cmake -S <fork> -B <fork>/build -DPLATFORM=cli -DCMAKE_BUILD_TYPE=Release` then `cmake --build <fork>/build -j`; binary at `<fork>/build/butterscotch`. Game speed is 60 fps (GEN8 gms2FPS=60.0).
- Unannotated gameplay MUST be provably identical to the pinned baseline fork binary (dual-binary gate, Task 4). Any engine change that alters vanilla sim is a failure even if it looks right.
- The predecessor's zero-mask differential gate (`VoidStrangerRecomp/tools/verify/differential.sh`) MUST stay green for every engine change.
- Time is RECORDED and VIRTUALIZED, never pinned: capture logs the actual per-frame deltaTime / os-time / audio-position environment; replay feeds it back exactly; restore resumes the virtual clock from the snapshot time base. Pinning that alters donor behavior is forbidden.
- Save states capture filesystem side-effects (save.vs / settings.vs / backup rotations) in a SANDBOXED save directory, restored atomically with memory/replay state. The game's own save system runs untouched inside the sandbox.
- Meta-visibility: invisible by default (forged consistent file/time lineage so the game never notices a rewind); an "authentic mode" toggle lets the game detect/react. Both modes implemented; invisible is default.
- Stage-1 restore is a functional interim, NOT seamless: process relaunch / cold-start latency (~7 s for a 5-min session incl. cold start), best-effort audio acceptable, with honest progress feedback. Instant seamless restore is P1b (out of this plan).
- New repo name `VoidStrangerAnnotated`, private on fabzter GitHub. Engine is a git submodule of `fabzter/butterscotch-voidstranger-harness` (branch `vs-harness`).
- Commits: plain git, path-scoped, author faboster@gmail.com (personal side project). Frequent small commits. The eval `commit` namespace is broken in this harness — do not use it.
- Igor/IDE compiles are NOT needed in this increment (engine + orchestration only). If a compile is ever required, Igor dies probabilistically at 'Found Project Format 2' — retry.
- bash may SIGKILL long jobs (exit 137); run long gates backgrounded with `timeout: 0`.

## Review Focus

The five input classes / failure modes most likely to bite a person using this, that no single task's happy-path test exercises:

1. **Mid-dialogue / mid-battle / mid-cutscene save points** — restore must reproduce transient VM state (alarms, textbox page index, battle turn), not just room+position. Pinned by the restore-oracle corpus (Task 8) covering these states, not just title/mid-room.
2. **Mouse + gamepad input during a recorded session** — VS uses both; a keyboard-only recording silently diverges. Pinned by Task 2's all-device round-trip test and Task 8's mouse/gamepad corpus entries.
3. **Time-gated logic across restore** (rhythm arrows, the orb minigame's "stand still 6 real seconds", credit/song timers) — replay at 100× must not let wall-clock leak. Pinned by Task 3's time-environment round-trip and a Task 8 corpus entry that exercises a real-time wait.
4. **Save-deleting / file-mutating events inside a sandbox** (White Void ending, fullreset) — restore must roll back filesystem side-effects, and the real user save must never be touched. Pinned by Task 5's sandbox isolation test and Task 8's file-mutation corpus entry.
5. **Rewind branching + meta-counter lineage** — quickload must not leak death-quit/fast-reload counters into the demon court in invisible mode, and authentic mode must let them through. Pinned by Task 6's lineage test (both modes) and Task 7's slot/branch model.

---

## File Structure

New repo `~/src/VoidStrangerAnnotated`:
- `engine/` — git submodule → butterscotch-voidstranger-harness @ vs-harness. Engine edits happen here, committed in the fork repo, pinned by the parent.
- `session/` — Python package: sandbox management, save-slot store, restore orchestration, oracle. One responsibility per module.
  - `session/sandbox.py` — sandboxed save-dir lifecycle + atomic file-state capture/restore.
  - `session/slots.py` — save-slot metadata store (JSON index + per-slot artifacts).
  - `session/restore.py` — replay-restore orchestration (cold boot + fast-forward tail + handback).
  - `session/oracle.py` — restore-correctness comparison (state dumps + pixels + files).
  - `session/lineage.py` — meta-visibility lineage forging (invisible vs authentic).
- `tools/` — `build_engine.sh` (configure+build fork), `run_game.sh` (interactive launch), `gate_engine_regression.sh` (dual-binary gate), `gate_restore.sh` (restore oracle driver).
- `tests/` — pytest for session/*; engine C tests live in the fork.
- `docs/` — design copy, runbooks, experience guide.
- `original/` (gitignored) — user's legal game copy + SHA256SUMS.txt.
- `.gitignore`, `README.md`, `.gitmodules`.

Engine (fork repo) new/modified files:
- `src/input_recording.c` / `.h` — extend to mouse + gamepad + time environment (Tasks 2, 3).
- `src/loop.c` — in-process fast-forward restore handback (Task 6); restore hotkeys (Task 7).
- `src/cli/args.c` — new flags: `--save-state-dir`, `--restore-slot`, `--meta-visibility`, `--time-log` (Tasks 3, 6, 7).
- `src/runner.c` — snapshot-time-base accessor for virtual clock resume (Task 6).
- `tests/` (fork) — C round-trip tests for input/time recording.

---

### Task 1: Repo scaffold + engine submodule + interactive launch

**Files:**
- Create: `~/src/VoidStrangerAnnotated/{.gitignore,README.md,.gitmodules}`
- Create: `~/src/VoidStrangerAnnotated/tools/build_engine.sh`, `tools/run_game.sh`
- Create: `~/src/VoidStrangerAnnotated/original/SHA256SUMS.txt` (gitignored dir; template committed at `docs/original-layout.md`)
- Submodule: `engine/` → `https://github.com/fabzter/butterscotch-voidstranger-harness.git` @ `vs-harness`

**Interfaces:**
- Produces: `tools/build_engine.sh` (no args; builds `engine/build/butterscotch`), `tools/run_game.sh <data.win> [--save-dir DIR]` (launches interactive windowed game). Later tasks call these.

- [ ] **Step 1: Create the repo + gitignore + README**

`mkdir -p ~/src/VoidStrangerAnnotated && cd ~/src/VoidStrangerAnnotated && git init -b main`. `.gitignore` mirrors VoidStrangerRecomp's hygiene: ignore `original/`, `tree/`, `yyp/`, `out/`, `*.win`, `*.dat`, `engine/build/`. README: one paragraph (what this is, you-must-own-the-game, link to design). Commit.

- [ ] **Step 2: Add the engine submodule pinned to the verified fork commit**

`git submodule add -b vs-harness https://github.com/fabzter/butterscotch-voidstranger-harness.git engine`. Pin to the current verified `vs-harness` HEAD (the commit the predecessor's gates pass on). Record the pinned SHA in `docs/engine-pin.md`. Commit `.gitmodules` + `engine`.

- [ ] **Step 3: Write build_engine.sh and verify it builds**

`tools/build_engine.sh`: `cmake -S engine -B engine/build -DPLATFORM=cli -DCMAKE_BUILD_TYPE=Release && cmake --build engine/build -j`. Run it; expected: `engine/build/butterscotch` exists, exit 0.

- [ ] **Step 4: Write run_game.sh and verify interactive launch (human playtest)**

`tools/run_game.sh`: launches `engine/build/butterscotch <data.win> --save-dir <sandbox>` windowed (NOT headless). Copy the user's legal `original/data.win` + audiogroups into `original/` (gitignored). Run; expected: a visible window, title screen, keyboard moves the player, audio plays. This is the P0 human-feel playtest — record observations (input feel, pacing, audio) in `docs/p0-playtest.md`. If presentation polish is wrong, note it; do NOT change sim behavior to fix feel.

- [ ] **Step 5: Create the private GitHub repo and push**

`gh repo create fabzter/VoidStrangerAnnotated --private --source . --push`. Verify the remote exists and `engine` submodule resolves. Commit any remaining scaffold.

---

### Task 2: All-device input recording (keyboard + mouse + gamepad)

**Files:**
- Modify: `engine/src/input_recording.c` (currently keyboard-only at `:163`), `engine/src/input_recording.h`
- Modify: `engine/src/backends/sdl2.c:516` (playback input suppression), `engine/src/loop.c:1394` (mouse position source)
- Test: `engine/tests/test_input_recording.c` (new) + CMake test registration

**Interfaces:**
- Consumes: existing `--record-inputs` / `--playback-inputs` flags and the keyboard transition format.
- Produces: extended input-log format covering keyboard transitions, mouse position+buttons+wheel per frame, gamepad button/axis state per frame (16 slots). Format version bumped; old keyboard-only logs still readable (back-compat reader). Function `InputRecording_writeFrame(FILE*, const Runner*)` and `InputRecording_readFrame(FILE*, Runner*)` (exact existing names — extend, don't rename).

- [ ] **Step 1: Write the failing C round-trip test**

`engine/tests/test_input_recording.c`: construct a synthetic frame with keyboard down/up + mouse move/button/wheel + gamepad button/axis on slot 0; write via the recording API to a temp file; read back; assert every field equals the original (including mouse room-coords and gamepad axis floats). Register in CMake (`enable_testing()` + `add_test`). Run: `cmake --build engine/build -j && ctest --test-dir engine/build -R input_recording`. Expected: FAIL (mouse/gamepad fields not recorded — read-back zeros).

- [ ] **Step 2: Extend the recording format + writer/reader**

In `input_recording.c`: bump format version; serialize mouse (x, y in room coords, button mask, wheel delta) and gamepad (per-slot button mask + axis values) each frame alongside keyboard transitions. Keep a back-compat path that reads v1 keyboard-only logs. Playback (`sdl2.c:516` suppression + `loop.c:1394` mouse source) must apply recorded mouse/gamepad, not live cursor. Run the test: expected PASS.

- [ ] **Step 3: Verify the predecessor gate still passes (no sim regression)**

Run `VoidStrangerRecomp/tools/verify/differential.sh` backgrounded (`timeout: 0`). Expected: VERDICT PASS (recording is observation; playback of the existing keyboard-only suite unchanged). If the format bump breaks the existing suite reader, fix back-compat until green.

- [ ] **Step 4: Commit (fork repo, then pin in parent)**

Commit in `engine/` (path-scoped). Update parent submodule pin + `docs/engine-pin.md`. Commit parent.

---

### Task 3: Time-environment capture + virtualized replay

**Files:**
- Modify: `engine/src/input_recording.c`/`.h` (add time channel), `engine/src/loop.c` (deltaTime source during replay), `engine/src/cli/args.c` (`--time-log`)
- Test: `engine/tests/test_time_replay.c` (new)

**Interfaces:**
- Consumes: Task 2's per-frame recording API.
- Produces: per-frame time record `{deltaTime_us, os_time_ms, audio_track_positions[]}` written to the time log; replay feeds these back so `delta_time` / os-time reads / audio positions during replay equal the recorded values exactly. Accessor `Runner_virtualTimeBase(const Runner*)` returning the snapshot time base for restore resume (used by Task 6).

- [ ] **Step 1: Write the failing time round-trip test**

`engine/tests/test_time_replay.c`: record a synthetic sequence of varying deltaTime + os-time + audio positions; replay; assert the runner's observed `delta_time`, os-time, and audio positions at each frame equal the recorded sequence (not wall-clock). Run: expected FAIL (replay currently uses wall-derived deltaTime).

- [ ] **Step 2: Implement time capture + virtualized playback**

Capture the actual per-frame time environment into the time log. During replay, source deltaTime/os-time/audio-position from the log, never the wall clock. Expose `Runner_virtualTimeBase`. Run test: expected PASS.

- [ ] **Step 3: Verify a real-time-wait gameplay path replays identically**

Using the predecessor harness, replay a short input segment that exercises a real-time wait (e.g. the orb minigame stand-still, or a credit/song timer) twice with the time log; assert state dumps byte-identical. Run backgrounded. Expected: identical.

- [ ] **Step 4: Run predecessor differential gate; commit fork + pin parent**

`differential.sh` expected PASS. Commit fork (path-scoped), update parent pin.

---

### Task 4: Dual-binary engine-regression gate

**Files:**
- Create: `tools/gate_engine_regression.sh`
- Create: `session/oracle.py` (comparison primitives reused by Task 8)
- Test: `tests/test_oracle.py`

**Interfaces:**
- Consumes: pinned baseline binary (Task 1 pin) + current build; predecessor state-dump + pixel-capture machinery.
- Produces: `gate_engine_regression.sh` runs baseline-binary vs modified-binary on the SAME `original/data.win` with the same input suite, compares per-frame state dumps + pinned-frame pixels; exit 0 = identical. `session/oracle.py` exposes `compare_state_dumps(a, b) -> Diff`, `compare_pixels(a, b, tolerance) -> Diff`, `compare_file_trees(a, b) -> Diff` (exact signatures; Task 8 reuses).

- [ ] **Step 1: Write the failing oracle unit tests**

`tests/test_oracle.py`: `compare_state_dumps` returns empty Diff for identical JSON dumps and a non-empty Diff locating the first divergent field for a one-cell change; `compare_pixels` returns empty for identical PNGs and flags a single changed sprite region; `compare_file_trees` flags an added/changed/removed file. Run: `pytest tests/test_oracle.py`. Expected: FAIL (module not defined).

- [ ] **Step 2: Implement session/oracle.py comparison primitives**

Implement the three comparators with structural (not hex-offset) diffing; pixel comparison per-channel max/mean/p99 + beyond-threshold count (reuse predecessor pixel-stage approach). Run tests: expected PASS.

- [ ] **Step 3: Write gate_engine_regression.sh and prove it catches a regression**

The script builds/locates baseline + current binaries, runs both on `original/data.win` with the canonical suite, dumps state + captures pixels, calls `session/oracle.py`. Prove the gate FIRES: temporarily perturb one byte of sim in a scratch build (or feed a known-divergent dump pair) and assert exit non-zero; then assert exit 0 on the clean current build. Run backgrounded.

- [ ] **Step 4: Commit**

`git add tools/gate_engine_regression.sh session/oracle.py tests/test_oracle.py && git commit`.

---

### Task 5: Sandboxed save directory + atomic file-state capture/restore

**Files:**
- Create: `session/sandbox.py`
- Test: `tests/test_sandbox.py`

**Interfaces:**
- Consumes: `tools/run_game.sh --save-dir` (Task 1).
- Produces: `Sandbox(path)` context manager creating an isolated save dir; `Sandbox.capture() -> FileSnapshot` (full file-state incl. save.vs/settings.vs/backups); `Sandbox.restore(FileSnapshot)` atomic rollback; `Sandbox.real_save_path` always points at the user's real save and is NEVER written by capture/restore. `FileSnapshot` is a content-addressed copy of the sandbox tree.

- [ ] **Step 1: Write the failing sandbox tests**

`tests/test_sandbox.py`: (a) capture then mutate then restore returns the tree byte-identical; (b) a save-deleting event (delete save.vs inside sandbox) is rolled back by restore; (c) the real save path is untouched after capture/restore of a sandbox that simulated a fullreset; (d) restore is atomic (a crash mid-restore leaves either old or new, never partial — simulate by interrupting). Run: expected FAIL.

- [ ] **Step 2: Implement session/sandbox.py**

Content-addressed file copy for capture; atomic dir-swap (rename) for restore; hard isolation of the real save path. Run tests: expected PASS.

- [ ] **Step 3: Commit**

`git add session/sandbox.py tests/test_sandbox.py && git commit`.

---

### Task 6: In-process fast-forward restore + meta-visibility lineage

**Files:**
- Modify: `engine/src/loop.c` (fast-forward restore handback; reuse `--fast-forward-speed` scaffolding at `:1500-1507`), `engine/src/runner.c` (virtual time-base resume), `engine/src/cli/args.c` (`--restore-slot`, `--meta-visibility`)
- Create: `session/lineage.py`, `session/restore.py`
- Test: `tests/test_lineage.py`, `tests/test_restore.py`

**Interfaces:**
- Consumes: Task 2 all-device log, Task 3 time log + `Runner_virtualTimeBase`, Task 5 `Sandbox`/`FileSnapshot`.
- Produces: `session/restore.py` `restore(slot, mode) -> RestoreResult` orchestrating cold boot + fast-forward tail + sandbox file restore + handback to interactive control. `session/lineage.py` `forge_lineage(snapshot, mode) -> LineagePlan`: invisible mode forges consistent file/time lineage so death-quit/fast-reload counters and boot lineage do not leak; authentic mode passes them through. Engine `--restore-slot N` fast-forwards the recorded tail then resumes realtime at the snapshot time base; `--meta-visibility invisible|authentic`.

- [ ] **Step 1: Write the failing lineage tests (both modes)**

`tests/test_lineage.py`: given a snapshot with death-quit counter [4,2]=3 and a fast-reload timestamp, invisible-mode `forge_lineage` produces a plan where the restored boot's counters/timestamps match the pre-save lineage (court sees no scumming); authentic-mode preserves the incremented counters. Assert the two plans differ exactly in the counter/timestamp fields. Run: expected FAIL.

- [ ] **Step 2: Implement session/lineage.py + engine restore flags**

Implement lineage forging (invisible default) and authentic pass-through. Engine: `--restore-slot` cold-boots then fast-forwards the recorded input+time tail hidden, restores sandbox files atomically, resumes the virtual clock from `Runner_virtualTimeBase`, hands back to realtime interactive control. Run lineage tests: PASS.

- [ ] **Step 3: Write restore orchestration tests + implement restore.py**

`tests/test_restore.py`: restore of a recorded slot reproduces the slot's state dump (use oracle.compare_state_dumps); invisible restore leaves meta-counters at pre-save values; authentic restore preserves them. Implement `session/restore.py`. Run: expected PASS.

- [ ] **Step 4: Verify predecessor gate + engine-regression gate green; commit**

`differential.sh` + `gate_engine_regression.sh` expected PASS (restore is opt-in; vanilla path unchanged). Commit fork + parent pin + session files.

---

### Task 7: Save-slot store + quicksave/quickload/rewind UX

**Files:**
- Create: `session/slots.py`
- Modify: `engine/src/loop.c` (quicksave/quickload/rewind hotkeys), `engine/src/cli/args.c` (`--save-state-dir`)
- Test: `tests/test_slots.py`

**Interfaces:**
- Consumes: Task 5 `Sandbox.capture`, Task 6 `restore`.
- Produces: `session/slots.py` `SlotStore(dir)` with `quicksave(label) -> SlotId` (captures input-log prefix + time-log + FileSnapshot + virtual time base + lineage metadata into a slot), `quickload(SlotId)`, `rewind(steps=1)` (load the previous slot in the branch history), `list() -> [SlotMeta]`. Slot index is JSON; per-slot artifacts are content-addressed. Engine hotkeys: quicksave (F9), quickload (F10), rewind (F11) — chosen to avoid the existing F1/F2/F3/F5/F6/F8/TAB/PAGEUP/PAGEDOWN bindings; remappable later. On-screen progress feedback during the ~7 s restore (honest interim UX).

- [ ] **Step 1: Write the failing slot-store tests**

`tests/test_slots.py`: quicksave creates a slot with all artifacts; quickload reproduces state; rewind loads the previous slot; branch history is preserved (saving after a rewind creates a new branch, old branch retained); list returns metadata. Run: expected FAIL.

- [ ] **Step 2: Implement session/slots.py + engine hotkeys**

Implement the slot store + branch history; wire engine hotkeys to call into the session layer (via a local control socket or CLI invocation — builder picks the IPC, must not perturb sim). Add progress feedback during restore. Run tests: PASS.

- [ ] **Step 3: Human playtest — quicksave/quickload/rewind in a real session**

Play interactively: quicksave mid-room, die, quickload (expect ~7 s restore, correct state), rewind across a branch. Record in `docs/p1a-playtest.md`. Verify the real user save is never touched.

- [ ] **Step 4: Commit**

Commit fork + parent pin + session/slots.py + tests.

---

### Task 8: Restore-correctness oracle corpus (the binding proof)

**Files:**
- Create: `tools/gate_restore.sh`, `session/oracle_corpus.py`
- Create: `tests/corpus/` (input segments + expected dumps for each state class)
- Test: `tests/test_restore_corpus.py`

**Interfaces:**
- Consumes: Task 4 `session/oracle.py` comparators, Task 6 `restore`, Task 7 `SlotStore`.
- Produces: `gate_restore.sh` runs the corpus: for each state class, record a session to that state, quicksave, continue/restore, and assert snapshot→restore→continue produces byte-identical state dumps AND pixels AND sandbox files vs an uninterrupted run. Exit 0 = all classes pass. `session/oracle_corpus.py` defines the corpus entries.

- [ ] **Step 1: Define the corpus covering the Review Focus state classes**

`session/oracle_corpus.py` entries (each = input segment + capture point): title screen; mid-room movement; mid-dialogue (textbox page index); mid-battle (turn/HP); demon-court (counters); post-death (limbo); a mode transition; a real-time-wait path (orb stand-still or timer); a mouse-driven interaction; a gamepad-driven interaction; a file-mutating event (sandboxed save-delete/fullreset). Each entry pins the exact state cells that prove the transient state survived.

- [ ] **Step 2: Write the failing corpus test**

`tests/test_restore_corpus.py`: for each corpus entry, run record→save→restore→continue and assert oracle comparators return empty Diffs (state, pixels, files). Run: expected FAIL (restore not yet wired to corpus / transient states diverge).

- [ ] **Step 3: Make the corpus pass (fix restore gaps it exposes)**

Iterate on Task 6 restore until every corpus entry passes. The mid-dialogue/mid-battle/time-wait entries are the ones most likely to expose gaps — fix the underlying restore, do NOT weaken the assertions. Run backgrounded; expected: all PASS.

- [ ] **Step 4: Tamper-prove the oracle fires**

Deliberately corrupt one restored state cell in a scratch run; assert the corpus gate exits non-zero at exactly that entry. Then assert clean run exits 0.

- [ ] **Step 5: Full gate sweep + commit**

Run `differential.sh` + `gate_engine_regression.sh` + `gate_restore.sh` — all expected PASS. Commit corpus + gate + tests. Update `docs/p1a-restore-proof.md` with the corpus results.

---

## Roadmap — subsequent plans (each its own spec + plan when reached)

These are NOT tasks in this plan; they are the remaining design phases, each to be brainstormed/planned as a separate increment once P1a ships:

- **P1b — Semantic memory snapshots:** the Runner-state serializer + pointer fixup + cache/surface/audio reconstruction; instant seamless restore; hybrid replay tails. Dominant risk: ~150-field Runner reconstruction correctness. Oracle: same corpus, instant-restore variant.
- **P2 — Toolkit foundation:** state inspector, room map + teleport, flag/mode toggles, exploration-kit skeleton UI (engine-side overlay).
- **P3 — Annotation database + curation:** schema + predicate language; curate the three recon catalogs into evidence-linked entries; authoring/preview tooling; tour routing metadata.
- **P4 — Ambient guided tour:** world-space signal renderer using donor sprites; predicate-driven glints/motifs; macro-progression route planner surface.
- **P5 — Director's commentary layer:** explicit toggleable panel; narrative-layer awareness; what-if annotations.
- **P6 — Completion + polish:** union-of-experiences ledger across branches (forced events marked), ending taxonomy, missable alerts, everything-documented scope phased core-spine-first; kit completeness.

## Self-Review

**Spec coverage:** P0 (Task 1), P1a replay save states (Tasks 2-8), all-device input (T2), time record/virtualize (T3), dual-binary identity gate (T4), sandbox file-state (T5), meta-visibility toggle (T6), quicksave/quickload/rewind + honest interim UX (T7), restore oracle incl. Review Focus classes (T8). P1b/P2-P6 explicitly deferred to roadmap. Owner decisions Q-A (toggle, T6), Q-C (union ledger — P6, noted), Q-B (everything-phased — P3/P6, noted) all mapped.

**Step scan:** each step is one action with a checkable result; code bodies omitted where signature+test determine them; exact flags/hotkeys/values pinned.

**Type consistency:** `InputRecording_writeFrame/readFrame`, `Runner_virtualTimeBase`, `Sandbox.capture/restore`, `FileSnapshot`, `compare_state_dumps/compare_pixels/compare_file_trees`, `forge_lineage`, `restore`, `SlotStore.quicksave/quickload/rewind/list` used consistently across tasks.

**Review Focus:** all five classes pinned to owning tasks (T8 corpus, T2, T3, T5, T6/T7).

**Proportion:** plan is task/decision-sized, not a code transcript; engine bodies left to implementers with exact interfaces.
