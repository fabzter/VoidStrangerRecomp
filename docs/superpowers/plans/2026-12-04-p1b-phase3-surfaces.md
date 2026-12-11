# P1b Phase 3 — Surfaces/Rendering/Time Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Pixel-identical restore: surface pixel readback/upload, renderer/GPU state, tilemap copy-back for persistent inactive rooms, fps/fpsReal measurement-window validation. Pixel comparison activates in the oracle this phase.

**Architecture:** SURF chunk gains pixel payloads (compressed, hashes over uncompressed); RNDR chunk carries GML-visible draw state + backend-independent GPU state; tilemap ownership rules per spec §4.11 (borrowed vs owned). Headless already runs hidden-window real GL (verified loop.c:1666) — no new infrastructure.

**Tech Stack:** C99, GL common surface path, CTest, pytest oracle corpus.

**Spec:** §6 (surfaces/rendering, amended SetPixels-only + sprt.count assertion), §4.11 (tile ownership), §12 rank 5 remainder + rank 6, §13 P3 (amended). Master plan rev3 Phase 3 row, M3.

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus to pass.

## Global Constraints

- Inherited master-plan constraints.
- Upload via GLCommon_surfaceSetPixels ONLY (Y-flip/batch-flush/binding-restore; surfaceUploadPixels forbidden — verified gl_common.c:417-454).
- Capture assertion: dataWin->sprt.count == gl->originalSpriteCount (tpag/txtr unchanged) — dynamic sprite creation hard-fails (r2 #7.1).
- Surface ids/tombstones preserved exactly (append-only monotonic ids); applicationSurfaceId rebind.
- Depth-buffer excluded unless Phase 0 verdict found observability (then M0 STOP path already taken).
- Native FBO/texture/depth handles never serialized; shader programs rederived; surface-backed texture handles resolve to restored ids.
- **Build/run convention (every task):** C tests: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; "Run → FAIL" for a new target = "No rule to make target"; "Run → PASS" = build + `ctest --test-dir engine/build-test -R <test_name> -V`. Python: `python3 -m pytest tests/<file> -q`. Corpus/oracle + gates need Release binary: `bash tools/build_engine.sh` first; then `bash tools/gate_restore.sh` / `bash tools/gate_engine_regression.sh`.

## Review Focus

1. **Y-flip silent pass** — symmetric test patterns pass both upload paths; fixtures MUST be vertically asymmetric.
2. **Inactive-room tilemap loss** — mutation in a persistent room while it is NOT current must survive restore (borrowed payload identity rules).
3. **Tombstone drift** — freed-surface slots shift ids if tombstones not preserved; surface_create returns wrong ids post-restore.
4. **fps/fpsReal window divergence** — first post-restore frames observable; rebase semantics must match uninterrupted lane.
5. **Transient state serialized** — batch/framebuffer/primitive state is per-frame derived; serializing it pins stale GL state.

---

### Task 1: SURF pixel payloads + restore upload

**Files:**
- Create: `engine/src/snapshot/capture_surfaces.c` (layer-3 backend adapter: SURF pixel payloads — top-down RGBA8 via surfaceGetPixels + applicationSurface flag + refs; extends Phase 2's metadata-only SURF). **B4 carry-forward: pixel restore uses the SERIALIZED applicationSurfaceId explicitly + TWO-PHASE table build/swap (build new color/FBO+depth fully before destroying old; failure cannot strand the live table) — same contract as Phase 2 Task 4, now with pixel payloads.**
- Modify: `engine/src/snapshot/install.c` (**layer-2: only invoke InstallPlan->installSurfaces callback; the actual slot recreation/SetPixels upload/dimension validation lives in the layer-3 adapter capture_surfaces.c — NO direct GL calls in install.c**, Neon confirm N3.2)
- Modify: `engine/src/gl_common/gl_common.c` + `engine/src/gl_common/gl_common.h` + `engine/src/gl/gl_renderer.c` + `engine/src/renderer.h` (**add originalTpagCount/originalTxtrCount tracking alongside originalSpriteCount — gl_common.h:188 only tracks sprt today; capture assertion requires tpag/txtr unchanged too**, Neon #13.6)
- Create: `engine/tests/test_surface_restore.c`
- Modify: `engine/CMakeLists.txt` (layer-3 adapter links SDL2+GL+renderer)

**Interfaces:**
- Consumes: Phase 2 slot-structure restore; Phase 0 Task 4 proof.
- Produces: pixel-exact SURF round-trip; DIGS surface slot map + color-pixel hashes (spec §11.2 P3 ownership).

- [ ] **Step 1: Failing test:** asymmetric-pattern surfaces (incl. application surface) capture→dirty→restore→pixel memcmp exact; tombstone positions preserved; surface_create id sequence exact; sprt.count assertion fires on dynamic sprite. **B4 fault-injection (review #1 confirmation): pixel restore uses the SERIALIZED applicationSurfaceId (not ambient); a SetPixels/glCreateSurface failure mid-rebuild leaves the OLD pixel table intact (two-phase build/swap).**
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_surface_restore` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_surface_restore && ctest --test-dir engine/build-test -R surface_restore -V` → passed.
- [ ] **Step 5: Tamper:** SetPixels→UploadPixels → asymmetric comparison MUST fail → restore. Also: drop a tombstone → id-sequence assert MUST fail → restore.
- [ ] **Step 6: Commit.**

### Task 2: RNDR chunk — renderer/GPU state

**Files:**
- Create: `engine/src/snapshot/capture_render.c` (drawColor/Alpha/Font/Halign/Valign, circlePrecision, gmlMatrices[5], currentShader, texFilter, blendFactors, cameraCurrent, drawDepth, legacyTextureCoordinates; backend-independent GPU state where GML-visible; **d3d nontrivial → hard-fail via the Phase-1-extracted `D3DState_hasNontrivial` (d3d_state.c, B5 carry-forward — checks mode/hidden/write/cull/perspective defaults + drawDepth != 0 + D3DState.models nonempty/recording; the Phase-1 capture already hard-fails this, Phase 3 consumes the same predicate, NOT a re-implementation that omits models/drawDepth)**).
- Modify: `engine/src/snapshot/install.c` (**layer-2: only invoke InstallPlan->installRenderState callback; reapply logic lives in layer-3 capture_render.c; transient state rebuilt not restored**, Neon confirm N3.2)
- Create: `engine/tests/test_render_state.c`

- [ ] **Step 1: Failing test:** draw-state round-trip exact; shader visuals pixel-compared on shader-heavy donor rooms; transient state NOT serialized (assert absent); nontrivial d3d → named hard-fail.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_render_state` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_render_state && ctest --test-dir engine/build-test -R render_state -V` → passed.
- [ ] **Step 5: Commit.**

### Task 3: Tilemap copy-back + persistent inactive rooms

**Files:**
- Modify: `engine/src/snapshot/capture_layers.c` (ROOM: **full tileElement + tilemapData payloads ALREADY captured in Phase 1 (ruling R7) — this task does NOT add capture; it focuses on the RESTORE-side oracle: the persistent-room tilemap oracle + rebind-validation evidence.** Synced 2026-12-06 with Phase 1 rev2 R7, review #13 confirmation).
- Modify: `engine/src/snapshot/install.c` (Phase-3-specific rebind validation evidence only — the copy-back identity rules themselves are Phase 2 scope)
- **`DataWin_loadRoomPayload` reload plumbing (`data_win.c`/`runner.c`) is NOT this task's scope: ownership lives in Phase 2 Task 1 (reconciliation R8b, deduplicated 2026-12-11) — Phase 3 CONSUMES the Phase-2 reload path; do not reimplement it here.**
- Create: `engine/tests/test_tilemap_persistent.c`

- [ ] **Step 1: Failing test:** fixture mutates a tile in a persistent room while INACTIVE, captures, restores → mutation survives; borrowed tiles rebind to correct room payload; lazy-unloaded room payload reloads; layer draw order exact.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_tilemap_persistent` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_tilemap_persistent && ctest --test-dir engine/build-test -R tilemap_persistent -V` → passed.
- [ ] **Step 5: Commit.**

### Task 4: fps/fpsReal validation + pixel oracle activation + tamper suite (P3 channels)

**Files:**
- Modify: `engine/src/snapshot/capture_time.c` (fps/fpsReal measurement-window semantics — **rank-5 instrumentation was dropped from Phase 0; do the fps/fps_real/date/time observability instrumentation HERE first (spec §12 rank 5, 1d), then decide rebase/serialize semantics**, Neon #13.5)
- Modify: `session/oracle_corpus.py` (pixel comparison ON for semantic lane; surface/tilemap tamper controls: artifact-level VSSNAP1 mutation + absence detection)
- Create: `tests/test_pixel_oracle.py`

- [ ] **Step 1: Failing tests:** first post-restore frames fps/fpsReal/date/time match uninterrupted lane; pixel-identical corpus subset (mid-room-movement, mid-battle, demon-court, mode-transition — exact corpus.json IDs, surface-heavy entries); **boundary-N pixel verification via DIGS surface pixel hashes (P1a screenshot at L2509 never fires for frame N post-install) + endpoint N+C via host screenshot** (Neon #11.1); tamper: one surface pixel byte → comparator MUST fail; surface absence → MUST fail; tilemap cell in persistent inactive room → MUST fail; tombstone position shift → MUST fail.
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_pixel_oracle.py -q` → failures (pixel comparison/tamper controls missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** semantic corpus subset pixel-exact + `bash tools/gate_restore.sh` (replay 13/13) + `bash tools/gate_engine_regression.sh` + `python3 -m pytest tests/ -q`.
- [ ] **Step 5: Commit.**

---

## Phase 3 gate (M3)

Pixel-identical corpus subset; surface/tilemap tamper controls red on mutation AND absence; fps/time window validated; regression + replay lanes green. Contrarian review per task + whole-phase review.
