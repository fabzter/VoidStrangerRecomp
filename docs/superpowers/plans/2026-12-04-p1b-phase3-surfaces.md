# P1b Phase 3 — Surfaces/Rendering/Time Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.
> **Amended 2026-12-14** post agy-review-r1 (14 findings, NO GREENLIGHT) + reconciliation-r1 (all findings adopted, controller rulings encoded). Original pre-Phase-2 outline superseded: this revision reflects the actual post-Phase-2 codebase.

**Goal:** Pixel-identical restore: surface pixel readback/upload, renderer/GPU state, tilemap copy-back correctness for borrowed/persistent rooms, fps/fpsReal measurement-window correctness. Pixel comparison activates in the oracle this phase.

**Architecture:** SURF chunk gains pixel payloads (mode 1, compressed, hashes over uncompressed); RNDR chunk carries GML-visible draw state + backend-independent GPU state; tilemap ownership per spec §4.11 with copy-on-write protection of donor memory. Headless already runs hidden-window real GL (loop.c hidden-window note, backends/sdl2.c SDL_WINDOW_HIDDEN) — no new infrastructure.

**Tech Stack:** C99, GL common surface path, CTest (Debug + ASan), pytest oracle corpus.

**Spec:** `docs/superpowers/specs/2026-12-02-voidstranger-annotated-p1b-design.md` §4.11, §6 (surfaces/rendering), §11.1–11.4, §12 ranks 5+6, §13 P3, §15 D3. Master plan rev3 Phase 3 row, M3. **Cite symbols/functions, never line numbers** (lines drift; agy r1 Finding 12).

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus expectations to pass — extend them; legacy behavior preservation constraints below are hard.

## Global Constraints

- Inherited master-plan constraints.
- **Layering ruling (reconciliation-r1):** capture/install stay layer-2 renderer-agnostic and vtable-mediated. `RendererSurfaceInstallSlot` gains optional pixel payload fields (`pixels`/`pixelLength`, NULL/0 default — metadata-only callers unchanged). Pixel upload moves INSIDE the backend `installSurfaceTable` implementation BEFORE old-table destruction. `capture_surfaces.c` is therefore layer-2 vtable-only code, NOT a layer-3 GL adapter; no GL casts or GL headers in snapshot-layer code. `capture_surfaces_meta.c` remains in layer 2 and keeps working for mode-0 artifacts (`test_install_surface_natural_failure`, `test_install_teardown` keep linking without SDL/GL).
- Upload path constraint unchanged: top-down RGBA8 through the Y-flip-correct shared helper extracted from `GLCommon_surfaceSetPixels` — NEVER `surfaceUploadPixels` (skips Y-flip/batch-flush/binding-restore).
- Dynamic-resource assertions must cover ALL creation channels: `gl->textureCount == gl->originalTexturePageCount` AND `dataWin->txtr.count == gl->originalTexturePageCount` AND `dataWin->tpag.count == gl->originalTpagCount` AND `dataWin->sprt.count == gl->originalSpriteCount` (findOrAllocTexturePageSlot grows `gl->textureCount`, not `dataWin->txtr.count`); `font_add_sprite` side door closed via `originalFontCount` record+check.
- Surface ids/tombstones preserved exactly (append-only monotonic ids); applicationSurfaceId rebind from the SERIALIZED id, never ambient.
- Depth-buffer content excluded per spec §6.1 (no donor 3D evidence), but newly created depth renderbuffers MUST be cleared to 1.0f (glModernCreateSurfaceDepth carry-forward fix).
- Native FBO/texture/depth handles never serialized; shader programs rederived; surface-backed texture handles resolve to restored ids.
- **Legacy-preservation hard constraints (agy r1 F1):** bit `0x20` of the semantic feature flags stays unassigned forever; `--capture-semantic` legacy mode stays 10-chunk flags=0; DIGS bit 13 sets only when a pixel-bearing SURF source is present and bit 15 only when RNDR is present (legacy `presentMask == 0x1FFF` preserved); SURF `mode=1` with `hasPixels=0` stays rejected with a reason containing the substring `"mode"`. Existing tests pinning these behaviors must pass unmodified.
- **Build/run convention (every task):** C tests: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; plus ASan: `cmake -S engine -B engine/build-asan -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=ON` — ctest must pass in BOTH before task commit. "Run → FAIL" for a new target = "No rule to make target"; "Run → PASS" = build + `ctest --test-dir engine/build-test -R <test_name> -V`. Python: `python3 -m pytest tests/<file> -q`. Corpus/oracle + gates need Release binary: `bash tools/build_engine.sh` first; then `bash tools/gate_restore.sh` / `bash tools/gate_engine_regression.sh` / `bash tools/gate_semantic.sh`.
- **CMake hazard awareness:** `test_install_teardown` manually enumerates `src/snapshot/*.c` instead of linking `butterscotch_snapshot_core`; `test_install_surface_natural_failure` compiles `capture_surfaces_meta.c` directly. Any new snapshot `.c` file requires explicit target updates.

## Review Focus

1. **Y-flip silent pass** — symmetric test patterns pass both upload paths; fixtures MUST be vertically asymmetric.
2. **Borrowed-donor mutation leaks** — borrowed tilemap/tile mutation mutates `dataWin` in place; copy-on-write must trigger before any mutation; persistent-room re-entry must see pristine donor data.
3. **Tombstone drift** — freed-surface slots shift ids if tombstones not preserved; surface_create returns wrong ids post-restore.
4. **Atomicity regression** — old surface table must survive any mid-install failure fully intact; probe with fault injection at each failure point.
5. **Transient state serialized** — batch/framebuffer/primitive state is per-frame derived; serializing it pins stale GL state.
6. **Vacuous pixel comparison** — single-process two-generation runs must not overwrite generation-0 artifacts; comparison must bind checked-in goldens, not self.

---

### Task 0: Cross-layer schema/codec/validator/flags/DIGS/Python parity (no behavior change)

**Files:**
- Modify: `engine/src/snapshot/vssnap_chunks_wire.h` (VssnapSurfSlot pixel fields + mode-1 layout; new `VssnapRndr` wire struct), `engine/src/snapshot/vssnap_chunks.c` (wire encode/decode), `engine/src/snapshot/vssnap_json_render.inc` (RNDR + pixel-bearing SURF renderers), `engine/src/snapshot/digs.c` (channels 13/15 conditional emission), `engine/src/snapshot/capture_semantic.h` + `.c` (feature flags 0x2/0x4, rndr fields, chunk-count whitelists), `session/vssnap.py` (python parity: decode/validate mode 1 SURF + RNDR + 12-chunk artifacts), `session/oracle_corpus.py` (DIGS presentMask/channel-count handling forward-compatible).
- Modify: `engine/tests/test_capture_semantic.c` (extension only — new cases, existing assertions untouched), `tests/test_vssnap.py`, `tests/test_slots_v2.py` (extension only).
- **Do NOT wire capture or install behavior in this task** — schema lands dark, consumers land in T1/T2.

**Interfaces:**
- Produces: mode-1 SURF wire format (`hasPixels` + `pixelPayloadLength` + payload, uint64-overflow-checked `expectedBytes = w*h*4` validation; reject `pixelPayloadLength != expectedBytes` when live+hasPixels; reject nonzero when !live or !hasPixels; cumulative decode cap `VSSNAP_SURF_MAX_DECODE_PIXEL_BYTES = 64 MiB`); RNDR wire schema covering the spec §6.2 field list; feature flags 0x2/0x4 allocated; DIGS channels 13/15 conditional-emission logic; C+Python validators in lockstep.

- [ ] **Step 1: Failing tests:** python decode round-trip of mode-1 SURF + RNDR fixtures; C decode rejects oversized/over-length/under-length payloads with exact reasons; cumulative-cap rejection; DIGS conditional emission matrix (no surf/no rndr → 0x1FFF; pixel surf only → bit 13; rndr only → bit 15; both → both).
- [ ] **Step 2: Build + run → FAIL** as per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** in Debug AND ASan; `python3 -m pytest tests/test_vssnap.py tests/test_slots_v2.py -q` green; full `python3 -m pytest tests/ -q` green (no regressions in existing artifact validation).
- [ ] **Step 5: Tamper:** craft mode-1 SURF with wrong payload length → decode MUST reject; flip feature bit combination → validator MUST reject. Restore.
- [ ] **Step 6: Commit.**

### Task 1: SURF pixel capture + atomic install-with-pixels

**Files:**
- Create: `engine/src/snapshot/capture_surfaces.c` + `.h` (**layer-2 vtable-only**: pixel capture via `vtable->surfaceGetPixels`; install via extended pixel-bearing slots through `vtable->installSurfaceTable`; NO GL headers/casts).
- Modify: `engine/src/renderer.h` (RendererSurfaceInstallSlot optional `pixels`/`pixelLength`), `engine/src/gl_common/gl_common.c` + `.h` (extract shared `glCommon_uploadSurfaceRgbaTopDown` helper reused by `GLCommon_surfaceSetPixels`; upload inside `GLCommon_installSurfaceTable` after each FBO passes `glCheckFramebufferStatus` and BEFORE `glCommon_deleteSurfaceObjects`; any failure destroys the new table only and returns false with the old table live; dynamic-resource count assertions), `engine/src/gl/gl_renderer.c` (`glModernCreateSurfaceDepth` clear-to-1.0f fix; count tracking), `engine/src/gl_legacy/gl_legacy_renderer.c` + `engine/src/noop_renderer.c` (slot-struct extension compiles; noop records payloads).
- Modify: `engine/src/snapshot/capture_surfaces_meta.c` (explicit disposition: stays for mode-0 artifacts; shared slot-map logic factored cleanly), `engine/src/snapshot/install.c` (remove the installRenderState hard-reject for installSurfaces-with-pixels path as applicable; invoke pixel-bearing install), `engine/src/loop.c` (switch v2 capture/restore/cold-start/post-frame hooks to pixel-bearing capture when feature enabled; keep mode-0 path for legacy artifacts).
- Create: `engine/tests/test_surface_restore.c`.
- Modify: `engine/CMakeLists.txt` (register new file + test incl. the manual-enumeration hazard targets).

**Interfaces:**
- Consumes: Task 0 schema; Phase 2 slot-structure restore.
- Produces: pixel-exact SURF round-trip; DIGS channel 13 surface pixel hashes (spec §11.2).

- [ ] **Step 1: Failing test:** vertically asymmetric patterns incl. application surface capture→dirty→restore→pixel memcmp exact; tombstone positions preserved; surface_create id sequence exact post-restore; count assertions fire on dynamic sprite/texture-page/font creation; **fault injection: failure after k-of-n surface uploads leaves the OLD pixel table fully intact and functional** (two-phase atomicity); depth renderbuffers cleared to 1.0f.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green.
- [ ] **Step 5: Tamper:** upload via surfaceUploadPixels → asymmetric comparison MUST fail; drop a tombstone → id-sequence assert MUST fail; skip depth clear → depth-state probe MUST fail. Restore each.
- [ ] **Step 6: Commit.**

### Task 2: RNDR chunk — renderer/GPU state

**Prerequisite engine fix (part of this task, lands first as its own commit):** blend-state unit canonicalization — `glGpuSetBlendMode` currently stores GLenums while `glGpuSetBlendModeExt` stores GML `bm_*` constants into the same fields; canonicalize on GML `bm_*` everywhere with correct initial values (`bm_src_alpha`/`bm_inv_src_alpha` pairs), fix missing `glBlendEquation(GL_FUNC_ADD)` reset, across gl/gl_legacy/noop. Donor evidence requiring correctness: `gpu_set_blendmode` 4×, `gpu_set_blendmode_ext` 1×, `gpu_set_blendenable` 2×, `gpu_set_colorwriteenable` 2×, `gpu_set_fog` 138×.

**Files:**
- Create: `engine/src/snapshot/capture_render.c` + `.h` (layer-2 vtable-mediated: drawColor/Alpha/Font/Halign/Valign, circlePrecision, gmlMatrices[5], currentShader, texFilter, blend state as canonical GML representation, colorWrite masks, alphaTest enable/ref, fog enable/color/range, depth-test/write/cull state where GML-reachable, cameraCurrent, drawDepth, legacyTextureCoordinates).
- Modify: `engine/src/renderer.h` (vtable getters `gpuGetFog`/`gpuGetAlphaTestRef`/`getDepthState`; `restoreRenderState` force-sync hook immune to early-return caches), `engine/src/gl/gl_renderer.c` + `gl_legacy_renderer.c` + `noop_renderer.c` (getters + force-sync implementations), `engine/src/snapshot/install.c` (installRenderState path; commit ordering: non-surface RNDR state after installSurfaces OR texFilter reapply across surfaces; transient batch/primitive reset; reject `drawDepth != 0` or `legacyTextureCoordinates`), `engine/src/loop.c` (wire renderCallback/installRenderState).
- Create: `engine/tests/test_render_state.c`.
- Modify: `engine/CMakeLists.txt`.

**Interfaces:**
- Consumes: Task 0 RNDR schema + blend canonicalization. Produces: RNDR round-trip; DIGS channel 15.
- **Policy (reconciliation-r1):** capture HARD-FAILS when `currentShader != -1` at frame boundary (donor always pairs shader_set/shader_reset within Draw events; custom uniforms/texture stages untracked). Decode/install validate `currentShader == -1` or valid compiled shader index.

- [ ] **Step 1: Failing test:** every RNDR field round-trips with NON-DEFAULT values (donor rooms alone never exercise them); synthetic GL draw-and-readback pixel proof: blend modes (bm_add, bm_complex), fog, alphaTest, colorWrite, texFilter, drawColor/Alpha, gmlMatrices produce identical pixels before/after restore; force-sync restore not defeated by early-return caches (probe: restore same-valued state after external GL mutation); nontrivial d3d → named hard-fail; nonzero drawDepth rejected on decode/install.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement** (blend canonicalization commit FIRST, then RNDR).
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green.
- [ ] **Step 5: Tamper:** restore via naive field mutation instead of force-sync → GL-state probe MUST fail; revert blend canonicalization → blend round-trip probe MUST fail. Restore each.
- [ ] **Step 6: Commit.**

### Task 3: Tilemap copy-on-write + rebind validation + persistent inactive-room oracle

**Files:**
- Modify: `engine/src/vm_builtins.c` (**copy-on-write**: `tilemap_set`/`tilemap_set_at_pixel`/`layer_tile_x/y` and any other mutation surface must copy borrowed `tilemapData`/`tileElement` into owned storage BEFORE mutating — `dataWin` stays strictly immutable; mutation probe: borrowed mutation then donor bytes re-verified pristine).
- Modify: `engine/src/snapshot/install.c` (validate `tilemap.rebind` against donor: roomIndex/layerId/layer existence/tilesData presence; malformed rebind rejected; never silently discard captured `wire->tile` when borrowed diverges), `engine/src/snapshot/capture_layers.c` (rebind-validation evidence capture side as needed).
- **`DataWin_loadRoomPayload` reload plumbing is Phase 2 scope — CONSUME, do not reimplement.**
- Create: `engine/tests/test_tilemap_persistent.c`.
- Modify: `engine/CMakeLists.txt`.

**Interfaces:**
- Consumes: Phase 2 room/persistent-room install. Produces: persistent-room tilemap oracle + rebind validation evidence.

- [ ] **Step 1: Failing tests (four named choreographies):** (a) borrowed tilemap mutated via tilemap_set → restore → restored visit correct AND leave+re-enter non-persistent room sees pristine donor tiles; (b) borrowed legacy tile mutated via layer_tile_x/y → restore → frame-N coordinates exact; (c) persistent room (`originalPersistent = true` — required by capture_layers hard-fail) mutated → leave room (lazy-unloading donor payload) → capture while inactive → re-enter + mutate again → restore to inactive-room snapshot → re-enter → frame-N persisted cell survives; (d) malformed tilemap.rebind rejected on install.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green.
- [ ] **Step 5: Tamper:** remove COW from one mutation surface → donor-pristine probe MUST fail; skip rebind validation → malformed-rebind probe MUST pass silently (red). Restore each.
- [ ] **Step 6: Commit.**

### Task 4: fps/fpsReal correctness + pixel oracle activation + tamper suite + baselines

**Files:**
- Modify: `engine/src/snapshot/install.c` (rebase `fpsWindowStartFrame = frameCount`, `fpsWindowStartNanos = nowNanos()`, `fpsRealFrameStartNanos` reset at commit), `engine/src/runner.c` (fps window correctness as needed), `engine/src/loop.c` (`captureScreenshot` generation-aware pattern: two-`%d` pattern formats (generation, frame); single-`%d` 100% backward compatible), `engine/src/cli/args.c` (plumbing as needed), `engine/src/snapshot/capture_time.c` (rank-5 observability instrumentation per spec §12 THEN semantics decisions).
- Modify: `session/oracle_corpus.py` (pixel comparison ON for semantic lane; `--screenshot <dir>/semantic.g%d.f%d.png --screenshot-at-frame` passing; PNG IEND verification; compare g0 vs g1 AND checked-in golden PNG; `--semantic-tamper` hook), `tests/test_pixel_oracle.py` (create), `tests/test_oracle_corpus.py` (tamper hook coverage), `tools/gate_semantic.sh` (promote `mid-battle` — 8 entries).
- Corpus: generate/check in golden PNGs for pixel-active entries per spec §11.1 (same goldens bind both lanes).

**Interfaces:**
- Produces: M3 gate evidence — pixel-identical corpus subset; tamper controls red on mutation AND absence.

- [ ] **Step 1: Failing tests:** (a) fps/fpsReal: rewind past a 1s window rollover → fps stays non-negative/finite (negative-fps regression probe); boundary-N restored values exact; virtualized channels (delta_time, current_time, get_timer, date builtins) byte-exact vs uninterrupted lane; fps/fpsReal explicitly EXCLUDED from uninterrupted-lane wall-clock equality per spec §11.4. (b) pixel oracle: corpus subset pixel-exact (mid-room-movement, mid-battle, demon-court, mode-transition); gen-0 and gen-1 PNGs BOTH exist distinct in single-process runs; tamper controls: artifact-level (corrupt SURF byte without rehash → container/DIGS decode rejection) AND comparator-level (valid re-encoded artifact with one surface pixel byte changed → DIGS[13] fail; surface absent → absence detection fail; tilemap cell in persistent inactive room → fail; tombstone shift → fail).
- [ ] **Step 2: Run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `python3 -m pytest tests/ -q` + `bash tools/gate_restore.sh` (13/13) + `bash tools/gate_engine_regression.sh` + `bash tools/gate_semantic.sh` (8/8) + ASan ctest. **Record baselines:** raw/compressed SURF byte sizes + surface-only capture/restore timings on file-mutating-event (3028 slots) and demon-court (3 live surfaces) as early §15 D3-envelope evidence.
- [ ] **Step 5: Commit.**

---

## Phase 3 gate (M3)

Pixel-identical corpus subset; surface/tilemap tamper controls red on mutation AND absence; fps/time window validated per the honest split; regression + replay + semantic gates green; ASan ctest green; SURF size/latency baseline recorded. Contrarian review per task + whole-phase review.
