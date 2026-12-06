# P1b Phase 5 — GUI + Full Corpus Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Ship the owner playtest build: save-state GUI (F1 + Back-hold/Start-tap, controller nav, modal meta-pause, input shield), full 13-entry semantic corpus + paused lane (both pause kinds), full 13-control tamper suite, failure-report chrome, migration utility, residuals register, D6 repo cleanup, LaunchServices pacing smoke.

**Architecture:** GUI is a NEW meta-panel renderer (debug_overlay.c is collision masks, NOT UI machinery — verified), drawn host-chrome AFTER captureScreenshot(0) BEFORE swap, forced present while paused. Slot status via control/slots_status.json. All navigation on a shielded meta-input channel.

**Tech Stack:** C99 engine overlay/input, Python session, pytest, bash gates, owner playtest.

**Spec:** §15 D9 (amended trigger/chord), §11 (full corpus/tamper), §14 (migration), §16 (acceptance), §13 P5. Master plan rev3 Phase 5 row, M5, Review Focus #5.

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus to pass (except the 4 D6-superseded authentic tests explicitly authorized in Task 5, Neon #8). GUI must not perturb vanilla sim (master anti-goal).

## Global Constraints

- Inherited master-plan constraints.
- F1 open/close: saveStateFilterHotkeys intercepts/consumes VK_F1 (incl. lastKey/lastNonSaveStateKey reconstruction) + filterSaveStateKeys filters it (F1 is a legacy debug key at loop.c:2219 — override like F10/F11).
- Controller: hold Back/Select + tap Start; while Back held, Start press/down/release suppressed from runner->gamepads AND InputRecording; release edges drained on close (Start is donor Pause; gp_select zero donor refs — verified).
- Panel nav: gamepad d-pad/left stick, A/face1=load, X/face3=snapshot, B/face2=close; **keyboard Up/Down=select, Enter=load, S=snapshot, Esc/F1=close** (Neon #14.2); all shielded from donor input.
- GUI draw pass AFTER captureScreenshot(0), BEFORE platformSwapBuffers; **while meta-paused, shouldRender=false after frame 1 (loop.c:2030) so host FB 0 is neither cleared nor re-blitted — every GUI-open frame MUST clear host FB 0, re-blit the frozen applicationSurfaceId (GLCommon_blitSurfaceToHost), draw the panel on top, then swap; ZERO GML Draw execution** (else macOS double/triple-buffer smearing, Neon #14.1); modal meta-pause excludes open duration from game time/recordings; audio suspends.
- Snapshot onto autosave: GUI button disabled + notice (D7).
- Dual-lane: semantic AND replay 13/13; regression gate green; pacing smoke (60fps) on the playtest build.
- **Build/run convention (every task):** C tests: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; "Run → FAIL" for a new target = "No rule to make target"; "Run → PASS" = build + `ctest --test-dir engine/build-test -R <test_name> -V`. Python: `python3 -m pytest tests/<file> -q`. GUI/corpus/gates/playtest need Release binary: `bash tools/build_engine.sh` first; then `bash tools/gate_restore.sh` / `bash tools/gate_engine_regression.sh`. Playtest launch: `bash tools/run_save_states.sh` (LaunchServices windowed).

## Review Focus

1. **Donor pixel contamination** — GUI drawn before screenshot capture pollutes goldens; draw-order contract is the guard.
2. **Input leak** — panel navigation reaching runner->keyboard/mouse/gamepads perturbs the sim; chord race leaks Pause.
3. **Meta-pause time leak** — open duration advancing game time/recordings breaks continuation parity.
4. **Vacuous GUI gate** — headless regression never opens the GUI; the non-perturbation test must script open/navigate/close mid-run.
5. **Tamper suite completeness** — all 13 controls + absence detection, artifact-level AND comparator-level.

---

### Task 1: Meta-panel renderer + slots_status + modal meta-pause

**Files:**
- Create: `engine/src/meta_ui/gui_panel.c` (NOT src/snapshot/ — layer-3 UI adapter per Neon #4; slot list: 3 user + autosave, occupancy/frame/room/time metadata, selected highlight, select/load/snapshot actions)
- Modify: `engine/src/loop.c` (host-chrome pass after screenshot/before swap; forced present while paused; modal meta-pause + audio suspend + meta-input shield)
- Modify: `session/slots.py` (slots_status.json atomic write on start + every mutation)
- Create: `engine/tests/test_gui_panel.c`
- Modify: `engine/CMakeLists.txt` (**explicitly add src/meta_ui/gui_panel.c — the src/*.c glob at :180 does NOT recurse into subdirectories**, Neon confirm N6d; test target links layer-3 UI adapter + renderer)

- [ ] **Step 1: Failing test:** panel renders slot metadata from slots_status.json; draw order verified (screenshot captured BEFORE panel draw — golden pixels clean); meta-pause excludes open duration (virtual time unchanged while open); audio suspended.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_gui_panel` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_gui_panel && ctest --test-dir engine/build-test -R gui_panel -V` → passed.
- [ ] **Step 5: Commit.**

### Task 2: F1 + controller chord + input shielding

**Files:**
- Modify: `engine/src/loop.c` (saveStateFilterHotkeys VK_F1 + lastKey reconstruction; Back-hold/Start-tap detection; Start-edge suppression while Back held; release drain on close)
- Modify: `engine/src/runner_keyboard.c` (**save-state-gated VK_F1 exclusion in RunnerKeyboard_onKeyDown (:45) AND RunnerKeyboard_simulatePress (:120) — both hardcode F9/F10/F11 only; without this, gameplay-key+F1 same frame leaks F1 into lastNonSaveStateKey/keyboard_lastkey; gated so vanilla stays byte-identical**, Neon #7.2)
- Modify: `engine/src/input_recording.c` (filterSaveStateKeys += VK_F1; suppressed Start edges never recorded)
- Modify: `engine/src/platformdefs.h` + `engine/src/cli/args.c` + `engine/src/loop.c` (**test-only `--test-gui-actions "open@N,down,up,load,close"` scripting hook — InputRecording filters F1/F9-F11 out of playback, so without this the headless non-perturbation gate cannot drive the GUI**, Neon #14.3)
- Create: `engine/tests/test_gui_input.c`

- [ ] **Step 1: Failing test:** F1 opens/closes, never reaches keyboard_lastkey/lastNonSaveStateKey or recordings; Back held frame T + Start tapped T or T+1 → GUI opens, zero Start edges to runner->gamepads/InputRecording, obj_pause never triggers; **Start tapped WITHOUT Back held → normal donor Pause DOES fire (vanilla Start unbroken — the earlier "Start 1 frame BEFORE Back still suppressed" assertion was physically impossible time-travel, removed per Neon #7.1)**; panel nav (d-pad/A/X/B + keyboard) zero donor input edges; close drains release edges.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_gui_input` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_gui_input && ctest --test-dir engine/build-test -R gui_input -V` → passed.
- [ ] **Step 5: Commit.**

### Task 3: GUI non-perturbation gate + full corpus + paused lane

**Files:**
- Modify: `session/oracle_corpus.py` (GUI scripted lane via --test-gui-actions: open mid-run, navigate keyboard AND gamepad, close without restoring, continue C frames; full 13-entry semantic lane; paused lane both kinds **with --headless-audio-null so Phase 4 per-voice GML-pause preservation is proven end-to-end in the corpus**, Neon #18)
- Create: `tests/test_gui_nonperturbation.py`

- [ ] **Step 1: Failing tests:** GUI lane asserts byte-identical pre-overlay screenshots + state dump + virtual time vs uninterrupted reference + zero leaked input edges; full 13-entry semantic corpus green; paused lane (global.pause AND runner->paused) capture→restore→resume byte-exact.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_gui_nonperturbation.py -q` → failures (GUI lane/corpus missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** semantic 13/13 + replay 13/13 (`bash tools/gate_restore.sh`) + regression gate + pytest.
- [ ] **Step 5: Commit.**

### Task 4: Full 13-control tamper suite + failure chrome + two-gen/rewind stress

**Files:**
- Modify: `session/oracle_corpus.py` (all 13 tamper controls artifact-level VSSNAP1 mutation + comparator-level, incl. surface/voice absence)
- Create: `session/tamper_vssnap.py` (**test-only chunk mutator: decompress → mutate target semantic field or drop a surface/voice → recompute chunk SHA-256 → re-deflate; raw byte flips fail trivially on container checksum without exercising semantic detection — the mutator makes the container PASS checksum so restore/DIGS/comparator itself must go red**, Neon #15.1)
- Modify: `engine/src/loop.c` / `session/slots.py` (user-visible restore-degraded notice chrome for D8)
- Create: `tests/test_tamper_suite.py`, `tests/test_rewind_stress.py`

- [ ] **Step 1: Failing tests:** each of the 13 controls (spec §11.3) individually mutated → restore/comparator MUST fail; absence of surface/voice → MUST fail; two-generation + rewind stress (deep chains) green; D8 notice visible + report path surfaced to user.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_tamper_suite.py tests/test_rewind_stress.py -q` → failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `bash tools/build_engine.sh && python3 -m pytest tests/test_tamper_suite.py tests/test_rewind_stress.py -q` → all green.
- [ ] **Step 5: Commit.**

### Task 5: Migration utility + residuals register + D6 cleanup + pacing smoke + playtest

**Files:**
- Create: `tools/migrate_p1a_slot.py` (replay legacy slot once → terminal boundary → capture VSSNAP1 → v2 slot; metadata migrated_from_slot_id/replay validation/physical_audio_best_effort)
- Create: `tests/test_migration.py`
- Create: `docs/p1b-residuals-register.md` (mixer fidelity, held-hardware input, unsupported families, depth-buffer result)
- Modify: `session/slots.py`, `session/restore.py`, **`session/lineage.py` (:10,352,412 still implement authentic mode), `engine/src/cli/args.c` (:81,500-508), `engine/src/loop.c` (:1132)** (remove --meta-visibility authentic / "deferred to P1b" strings — D6); `tools/run_save_states.sh` (--restore-lane forwarding + P1b hotkey banner)
- **D6 test-update authorization (Neon #8 — scoped exception to NEVER-modify-tests):** update exactly the 4 D6-superseded tests — `tests/test_slots.py:740,746`, `tests/test_restore.py:280`, `tests/test_lineage.py:132-191` — to assert rejection of any non-invisible mode WITHOUT "deferred to P1b" wording. Strictly D6 retirement; parity goldens/corpus NEVER touched.
- Create: `tools/pacing_smoke.sh` (**launch via SlotSession(spawn_mode="windowed") with --exit-at-frame 240, compute median INTER-FRAME delta from the recorded --time-log (os_time_ms deltas, matching commit a0b0026) — --trace-frames logs frame WORK time not pacing; fail clearly if run outside a macOS GUI session**, Neon #15.2)

- [ ] **Step 1: Failing tests:** migration round-trip: real P1a slot → semantic restore byte-exact vs P1a replay; residuals register written with concrete evidence; zero `authentic` strings in session CLI/errors; pacing smoke median frame delta <20ms.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_migration.py -q` → failures; `bash tools/pacing_smoke.sh` → missing script.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `python3 -m pytest tests/ -q` + `bash tools/gate_restore.sh` + `bash tools/gate_engine_regression.sh` + `bash tools/pacing_smoke.sh` (median frame delta <20ms) + migration parity test green.
- [ ] **Step 5: Owner playtest build** delivered; owner plays (fresh boot or migrated slot); feedback loop open.
- [ ] **Step 6: Commit** (both repos).

---

## Phase 5 gate (M5)

Strict corpus green BOTH lanes; GUI non-perturbation proven; 13-control tamper suite + absence; migration parity; residuals register; D6 cleanup; pacing smoke; owner playtest. Contrarian review per task + whole-branch review at phase end. P1b acceptance = spec §16 all true.
