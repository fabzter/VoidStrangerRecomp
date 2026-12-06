# P1b Phase 4 — Audio + Segmented Recording Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Mandatory-exact semantic audio restore (D4), deterministic hermetic audio for the oracle, segmented input/time recording with bounded memory + dense-v2 stitching for replay fallback, D3 latency measurement with real surfaces+audio, autosave cadence enabled.

**Architecture:** AUDI chunk = semantic voice table + counters + group/listener/master + loadedAudioGroupMask. Hermetic mode = miniaudio noDevice + synchronous per-frame PCM pump (NEVER realtime null backend). Segments cut at snapshot/restore boundaries, re-anchor on in-process restore, stitch to dense v2 for the P1a fallback lane.

**Tech Stack:** C99 miniaudio backend, CTest, pytest, bash gates.

**Spec:** §7 (audio, amended group-mask), §9 (segmented recording/hybrid tails), §12 rank 4, §13 P4, §15 D3/D4. Master plan rev3 Phase 4 row (noDevice guards, capped-dt alignment, quantified memory cliff), M4.

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus to pass. Plain --headless WITHOUT the new flag keeps NoopAudioSystem (regression gate baseline-identical).

## Global Constraints

- Inherited master-plan constraints; D4: semantic audio mandatory-exact, realization failure → D8 report+fallback, NEVER best-effort silence.
- `--headless-audio-null` = ma_engine_config.noDevice=MA_TRUE + ma_engine_read_pcm_frames() pumped synchronously in maUpdate; maSuspend/maResume/maDestroy guarded on !noDevice (ma_engine_get_device() NULL then — verified ma_audio_system.c:609-617).
- Pump aligns with capped-dt convention (loop.c:2306 caps dt 0.1f for audio update; AudioTrackPosition_advanceVirtual: cursors uncapped, fades capped).
- maPlaySound bounds-check audioGroups[sound->audioGroup] (verified unguarded :358); audiogroups prevalidated/loaded during decode-before-commit; fmodSystem==nullptr asserted.
- Physical mixer fractional phase = documented residual, not a posture exemption.
- D3 latency measured with REAL surface readback + REAL audio decode (hard-depends Phase 3); ≤100ms stretch / ≤250ms target / 2s ceiling (ratified).
- Segmented recording: dense-v2 stitching preserves init + initial_rng_seed + 0..N-1 density so session/restore.py fallback works unchanged.
- **Build/run convention (every task):** C tests: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; "Run → FAIL" for a new target = "No rule to make target"; "Run → PASS" = build + `ctest --test-dir engine/build-test -R <test_name> -V`. Python: `python3 -m pytest tests/<file> -q`. Latency/corpus/gates need Release binary: `bash tools/build_engine.sh` first; then `bash tools/gate_restore.sh` / `bash tools/gate_engine_regression.sh`.

## Review Focus

1. **Nondeterministic audio digests** — realtime null backend advances cursors by wall clock under uncapped headless FPS; only the synchronous pump is deterministic.
2. **Vacuous audio gate** — NoopAudioSystem []==[] passes everything; the gate MUST run real MaAudioSystem state.
3. **Group-load segfault** — cold restore before obj_game_Create_0 loads groups → unguarded index crash; mask + prevalidation required.
4. **Silent realization failure** — loop.c:1103 warns+continues today; D4 demands abort→D8.
5. **Fallback broken by segments** — D8/two-generation/held-key lanes need dense v2; stitching must be deterministic and re-anchored.

---

### Task 1: Hermetic deterministic audio mode

**Files:**
- Modify: `engine/src/platformdefs.h` + `engine/src/cli/args.c` (`--headless-audio-null`)
- Modify: `engine/src/loop.c` (select MaAudioSystem with noDevice config when flag set; **ALSO fix loop.c:1361 `if (!args.headless) options.parseAudo = true` → parse AUDO when headless-audio-null is set, else every embedded sound fails with audo.count==0**, Neon #12.1)
- Modify: `engine/src/audio/miniaudio/ma_audio_system.c` (noDevice init: fixed config.channels=2/sampleRate=48000, skip ma_device_init/uninit when noDevice; synchronous pump in maUpdate; guarded suspend/resume/destroy; **force BS_SOUND_FLAG_ASYNC off under noDevice — the async load thread (ma_audio_system.c:389) makes external sounds nondeterministic under synchronous pumping**, Neon #12.1)
- Create: `engine/tests/test_audio_null_device.c`

- [ ] **Step 1: Failing test:** two identical headless runs with the flag → AUDI voice cursors/positions bit-identical (determinism); suspend/resume/destroy with noDevice → no crash; plain --headless still NoopAudioSystem (regression unchanged).
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_audio_null_device` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_audio_null_device && ctest --test-dir engine/build-test -R audio_null_device -V` → passed; then `bash tools/build_engine.sh && bash tools/gate_engine_regression.sh` → PASS.
- [ ] **Step 5: Commit.**

### Task 2: AUDI capture/realize + group mask + counters

**Files:**
- Create: `engine/src/snapshot/capture_audio.c` (layer-3 adapter: voice table instanceId/soundIndex/positionSeconds/playing/looping/gain/pitch/fade fields; nextInstanceCounter; listener/group gains; requestedMasterGain; lastMusicInstance; loadedAudioGroupMask)
- Modify: `engine/src/snapshot/install.c` (**layer-2: only invoke InstallPlan->realizeAudio callback; the actual playSoundWithInstanceId/seek/handback-gain/fade/pitch/paused realization + counter reconciliation + group/listener/master restore lives in layer-3 capture_audio.c — NO direct audio calls in install.c**, Neon confirm N3.2; **windowed/null-device cold-start parity here — moved from Phase 2**, Neon #11.2)
- Modify: `engine/src/audio_system.h` + `engine/src/audio/miniaudio/ma_audio_system.h` + `ma_audio_system.c` (**add vtable capability getters/setters: nextInstanceCounter, listenerPosition, listenerGains, 5-field groupGains fade tuples, loadedAudioGroupMask, per-voice gmlPaused vs engine-pause — none exist today**, Neon #12.3; **fix maGroupLoad/maGroupIsLoaded to be INDEX-ADDRESSED and IDEMPOTENT — current arrput append-only duplicates 167MB/127MB DataWin objects per restore and sparse indices segfault audioGroups[2]**, verified :946-987, Neon #12.2; bounds-check maPlaySound; per-voice GML-pause preservation moved from P2 per r2 #6)
- Create: `engine/tests/test_audio_restore.c`

- [ ] **Step 1: Failing test:** voices/fades/pause/loop round-trip exact (null-device digests); cold restore preloads groups (no segfault); counter reconciliation prevents id collision; GML-paused voice stays paused across engine pause/restore; fmodSystem non-null → hard-fail.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_audio_restore` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_audio_restore && ctest --test-dir engine/build-test -R audio_restore -V` → passed.
- [ ] **Step 5: Commit.**

### Task 3: D4 fault-injection gate + audio tamper controls

**Files:**
- Modify: `engine/src/loop.c` (realization failure path: abort → failure_report + restore_failed.json, never warn+continue)
- Modify: `session/oracle_corpus.py` (audio tamper: instance id / cursor / fade remaining mutation → MUST fail; voice ABSENCE → MUST fail)
- Create: `tests/test_audio_fault_injection.py`

- [ ] **Step 1: Failing tests:** inject post-prevalidation realization failure (exhausted slot / failing decoder hook) → D8 report + fallback triggered, zero silent continuation; tamper voice cursor → comparator red; remove a voice → comparator red.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_audio_fault_injection.py -q` → failures (fault path/tamper controls missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `bash tools/build_engine.sh && python3 -m pytest tests/test_audio_fault_injection.py -q` → all green.
- [ ] **Step 5: Commit.**

### Task 4: Segmented recording + re-anchoring + dense stitching

**Files:**
- Modify: `engine/src/input_recording.c` + `engine/src/input_recording.h` + `engine/src/loop.c` (segment cut at snapshot boundaries; **BOTH InputRecording AND TimeRecording accumulate recordedFrames in RAM — reset BOTH**, Neon #12.4; live memory bounded to current segment; re-anchor on in-process restore)
- Modify: `session/slots.py` (segment links in checkpoint records), `session/restore.py` (dense-v2 stitching for fallback: init + seed + 0..N-1 for BOTH logs)
- Create: `tests/test_segmented_recording.py`

- [ ] **Step 1: Failing tests:** 10k-frame multi-segment run: recordedFrames resets to 0 at every boundary, peak live memory O(segment_frames) independent of session length (quantified, r2 #7.2); in-process restore re-anchors recorder at N; stitched dense log byte-identical to monolithic recording; D8 fallback + two-generation + held-key-release lanes work on stitched logs.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_segmented_recording.py -q` → failures (segmentation/stitching missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `bash tools/build_engine.sh && python3 -m pytest tests/test_segmented_recording.py -q` → all green.
- [ ] **Step 5: Commit.**

### Task 5: D3 latency measurement + autosave enable

**Files:**
- Create: `tools/measure_restore_latency.sh` (**Release build engine/build/butterscotch ONLY — Debug/ASan falsely blows the 250ms target**; real surfaces + null-device audio; measure capture AND restore separately, excluding process startup; representative corpus states; report vs budget, Neon #12.5)
- Modify: `session/slots.py` / `engine/src/loop.c` / `engine/src/platformdefs.h` / `engine/src/cli/args.c` (autosave cadence ENABLED: room transition + 60s stepped play; named-slot repoint; **explicit `--enable-autosave`/`--disable-autosave` flag — oracle corpus runs MUST disable autosave or spontaneous room-transition/60s autosaves inject unexpected control requests and stall oracle tests**, Neon #12.5)
- Create: `tests/test_autosave_cadence.py`

- [ ] **Step 1: Failing tests:** latency report exists with per-state measurements; ordinary states ≤250ms (target), worst ≤2s (ceiling) — if exceeded, that is a GATE FAILURE surfaced to owner, not a number to massage; autosave fires on room transition and 60s, repoints pointer, never mutates old checkpoints; user snapshot never targets autosave.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_autosave_cadence.py -q` → failures; `bash tools/measure_restore_latency.sh` → missing script.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** latency report + `python3 -m pytest tests/ -q` + `bash tools/gate_restore.sh` + `bash tools/gate_engine_regression.sh`.
- [ ] **Step 5: Commit.**

---

## Phase 4 gate (M4)

Audible exact-state restore (deterministic digests non-vacuous); D4 fault-injection → D8 proven; voice-absence tamper red; memory cliff quantified-bounded; stitching preserves fallback lanes; latency within ratified budget; autosave enabled+verified; regression + replay lanes green. Contrarian review per task + whole-phase review.
