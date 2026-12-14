# P1b Phase 3 — Surfaces/Rendering/Time Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.
> **Amended 2026-12-14 r1** post agy-review-r1 (14 findings) + reconciliation-r1. **Rev2 same day** post agy-review-r2 (3 P0/5 P1/3 P2) + contrarian-review-r1 (2 P1/5 P2/1 P3) — consolidated patch, all findings adopted except the blend-equation reset which is REJECTED on reference-semantics evidence (see Task 2), and agy's "reject all unassigned feature bits" which is REJECTED on immutable-test evidence (see Task 0).

**Goal:** Pixel-identical restore: surface pixel readback/upload, renderer/GPU state, tilemap copy-back correctness for borrowed/persistent rooms, fps/fpsReal measurement-window correctness. Pixel comparison activates in the oracle this phase.

**Architecture:** SURF chunk gains pixel payloads (mode 1, compressed, hashes over uncompressed); RNDR chunk carries GML-visible draw state + backend-independent GPU state; tilemap ownership per spec §4.11 with copy-on-write protection of donor memory. Headless already runs hidden-window real GL (loop.c hidden-window note, backends/sdl2.c SDL_WINDOW_HIDDEN) — no new infrastructure.

**Tech Stack:** C99, GL common surface path, CTest (Debug + ASan), pytest oracle corpus.

**Spec:** `docs/superpowers/specs/2026-12-02-voidstranger-annotated-p1b-design.md` §4.11, §6, §11.1–11.4, §12 ranks 5+6, §13 P3, §15 D3. Master plan rev3 Phase 3 row, M3. **Cite symbols/functions, never line numbers.** **Spec supersession notes (controller rulings, filed as spec amendments in the same commit series as this revision):** §6.1's "upload through GLCommon_surfaceSetPixels ONLY" is superseded by upload-inside-installSurfaceTable via a shared extracted helper (the only atomicity-correct reading; the never-`surfaceUploadPixels` constraint stands); §6.2's `blendFactors` field is dead engine-wide and is replaced by canonical GML blend-state representation; §13's Phase-3 day window is re-baselined (see Schedule note).

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus expectations to pass — extend them; legacy behavior preservation constraints below are hard.

## Global Constraints

- Inherited master-plan constraints.
- **Layering ruling:** capture/install stay layer-2 renderer-agnostic and vtable-mediated. `RendererSurfaceInstallSlot` gains optional pixel payload fields (`pixels`/`pixelLength`, NULL/0 default). Pixel upload happens INSIDE the backend `installSurfaceTable` implementation BEFORE old-table destruction. `capture_surfaces.c` is layer-2 vtable-only — NO GL headers/casts in snapshot-layer code. `capture_surfaces_meta.c` remains layer-2 and keeps working for mode-0 artifacts (`test_install_surface_natural_failure`, `test_install_teardown` keep linking without SDL/GL).
- **Static-asset count validation ruling:** layer-2 cannot inspect `gl->` directly — add `validateStaticAssetCounts` (or equivalent) to `RendererVtable`, implemented across gl/gl_legacy/noop, asserting `gl->textureCount == gl->originalTexturePageCount` AND `dataWin->txtr.count == gl->originalTexturePageCount` AND `dataWin->tpag.count == gl->originalTpagCount` AND `dataWin->sprt.count == gl->originalSpriteCount` (`findOrAllocTexturePageSlot` grows `gl->textureCount`, not `dataWin->txtr.count`). `originalFontCount` is a `data_win` concern, not renderer: recorded during `DataWin_parse` alongside the other `original*Count` fields, asserted unchanged at capture (`font_add_sprite` side door).
- Upload path: top-down RGBA8 through the Y-flip-correct shared helper extracted from `GLCommon_surfaceSetPixels` — NEVER `surfaceUploadPixels`.
- Surface ids/tombstones preserved exactly; applicationSurfaceId rebind from the SERIALIZED id.
- Depth-buffer content excluded per spec §6.1, but newly created depth renderbuffers MUST be cleared to 1.0f (glModernCreateSurfaceDepth carry-forward).
- Native handles never serialized; shader programs rederived; surface-backed texture handles resolve to restored ids.
- **Legacy-preservation hard constraints:** bit `0x20` of semantic feature flags stays unassigned; `--capture-semantic` legacy mode stays 10-chunk flags=0; DIGS bit 13 keys off the artifact being pixel-bearing (`featureFlags & 0x2`), NOT off runtime slot content — a valid zero-live-slot pixel-SURF artifact still emits channel 13 hashing its slot/tombstone map — and bit 15 keys off `0x4`/RNDR presence; **metadata-only SURF artifacts (`0x1` without `0x2`) keep `presentMask == 0x1FFF` exactly as today** (Task 0 no-behavior-change guard); SURF live-slot `mode=1` with `hasPixels=0` stays rejected with a reason containing `"mode"`.
- **Coherence-based rejection, never unknown-bit rejection:** unassigned/high feature bits remain accepted as provenance noise (immutable tests use `0x20` in test_capture_semantic.c and `0x100000001` in test_vssnap_container.c). Validator rejections are coherence-only per the Task 0 truth table.
- **Canonical re-encode copy policy:** the decode-time canonical re-encode heap copy in `capture_semantic.c`/`install.c` is KEPT as-is (cheap at Void Stranger surface sizes, bounded by the 64 MiB decode cap; size/latency baseline recorded in Task 4). No streaming-hash redesign this phase.
- **Fault-injection seam (named):** GL entry points are assignable glad-style pointers — tests override them locally (the `test_install_surface_natural_failure` pattern reassigning entries via platformGetProcAddress). The k-of-n upload atomicity probe uses a test-local `glTexSubImage2D` override. NEVER add production `#ifdef` test hooks in gl_common.
- **Build/run convention (every task):** C tests Debug: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; ASan: same with `-B engine/build-asan -DENABLE_ASAN=ON` — ctest must pass in BOTH before task commit. **ASan linking rule:** every new Phase-3 CTest target MUST carry `if(TARGET butterscotch_asan_opts) target_link_libraries(<target> PRIVATE butterscotch_asan_opts) endif()` — `butterscotch_vssnap`/`butterscotch_snapshot_core` link it PRIVATE so it never propagates transitively; a target missing it either fails to link (undefined `__asan_*`) or silently runs uninstrumented. Never set `ASAN_OPTIONS=detect_leaks=1` on macOS arm64 (rc=134 unsupported, master-plan verified). "Run → FAIL" for a new target = "No rule to make target"; PASS = build + `ctest --test-dir engine/build-test -R <test> -V`. Python: `python3 -m pytest tests/<file> -q`. Corpus/gates need Release: `bash tools/build_engine.sh` first; then `bash tools/gate_restore.sh` / `bash tools/gate_engine_regression.sh` / `bash tools/gate_semantic.sh`.
- **CMake hazard:** `test_install_teardown` manually enumerates `src/snapshot/*.c`; `test_install_surface_natural_failure` compiles `capture_surfaces_meta.c` directly. New snapshot `.c` files require explicit target updates.

## Review Focus

1. **Y-flip silent pass** — fixtures MUST be vertically asymmetric.
2. **Borrowed-donor mutation leaks** — copy-on-write must trigger before any mutation of borrowed tile data; persistent-room re-entry must see pristine donor data.
3. **Tombstone drift** — surface_create id sequence exact post-restore.
4. **Atomicity regression** — old surface table fully intact after any mid-install failure.
5. **Transient state serialized** — batch/framebuffer/primitive state is per-frame derived.
6. **Vacuous pixel comparison** — single-process two-generation runs must not overwrite gen-0 artifacts; comparison must bind checked-in goldens.
7. **Pixel-neutrality of representation fixes** — blend canonicalization must be byte-neutral on donor-visible output; prove it, don't assume it.

---

### Task 0: Cross-layer schema/codec/validator/flags/DIGS/Python parity (no behavior change) — est. 2 person-days

**Files:**
- Modify: `engine/src/snapshot/vssnap_chunks_wire.h` (VssnapSurfSlot pixel fields + mode-1 layout; `VssnapRndr` wire struct), `engine/src/snapshot/vssnap_chunks.c`, `engine/src/snapshot/vssnap_json_render.inc`, `engine/src/snapshot/digs.c` (channels 13/15 conditional emission), `engine/src/snapshot/capture_semantic.h` + `.c` (feature flags, rndr fields, chunk-count whitelists, VssnapDigsSource surf/rndr inputs), `engine/src/snapshot/install.c` (`install_validate_surface_metadata` flag-coherence update — lands in THIS task alongside the other validators, not Task 1), `session/vssnap.py` (python parity), `session/oracle_corpus.py` (era-aware mask/channel-count handling).
- Modify (extension only): `engine/tests/test_capture_semantic.c`, `tests/test_vssnap.py`, `tests/test_slots_v2.py`.
- **No capture or install behavior wiring in this task** — schema lands dark.

**Interfaces / exact contracts:**
- **Feature-flag semantics (pin exactly, ADDITIVE):** `0x1` = SURF chunk present (required whenever SURF is present). `0x2` = SURF carries mode-1 pixels — REQUIRES `0x1` (`0x2` without `0x1` is a hard decode error). `0x4` = RNDR chunk present. When `0x1` is set without `0x2`, ALL live slots must be `mode==0, hasPixels==0, pixelPayloadLength==0`; when `0x1|0x2` is set, all live slots must be `mode==1` with exact payload lengths.
- **Feature-flag × chunk-count truth table (pin exactly):** legal combinations: `(flags=0x0, 10 chunks)` legacy; `(0x1, 11)` metadata SURF; `(0x1|0x2, 11)` pixel SURF; `(0x4, 11)` RNDR only; `(0x1|0x4, 12)`; `(0x1|0x2|0x4, 12)`. All other count/flag/chunk combinations reject as incoherent. Unassigned/high bits stay ACCEPTED as provenance noise per Global Constraints — rejections are coherence-only.
- **Tombstone encoding pinned:** dead slots (`present==0`) encode `mode=0, width=0, height=0, hasPixels=0, pixelPayloadLength=0` in BOTH mode-0 and mode-1 SURF chunks; a dead slot carrying mode-1 or payload bytes is decode rejection. The legacy `mode==1 && hasPixels==0` rejection (reason containing `"mode"`) is scoped to LIVE (`present==1`) slots — real captures carry thousands of tombstones (`file-mutating-event`: 3026), so an unscoped rejection would fail every snapshot's own decode.
- **Mode-1 validation:** uint64-overflow-checked `expectedBytes = w*h*4`; live+hasPixels requires `pixelPayloadLength == expectedBytes`; `!live || !hasPixels` requires zero; cumulative decode cap `VSSNAP_SURF_MAX_DECODE_PIXEL_BYTES = 64 MiB`.
- **DIGS conditional emission matrix (pin exactly):** no surf/no rndr → `0x1FFF`; metadata-only SURF (`0x1` without `0x2`) → `0x1FFF` (UNCHANGED BEHAVIOR — assert on live v2 artifacts at task end); pixel-bearing SURF (`0x1|0x2`) → bit 13 set even with zero live slots; RNDR present (`0x4`) → bit 15 set; combinations additive. Oracle rule: `popcount(presentMask) == len(digests)`, era-aware expected masks.
- **Rejection coherence cases for Step 5:** `0x2` without `0x1`; `0x2` with mode-0-only SURF; `0x4` without RNDR chunk; RNDR chunk without `0x4`; chunk-count/flag mismatch per the truth table. Unknown/high bits accepted.

- [ ] **Step 1: Failing tests:** python+C decode round-trip of mode-1 SURF + RNDR fixtures; over/under-length rejections with exact reasons; cumulative-cap rejection; the full DIGS emission matrix incl. metadata-only-SURF → `0x1FFF`; truth-table coherence rejections incl. additive-bit semantics (`0x2` alone rejected, `0x1|0x2` accepted); tombstone live/dead scoping; unknown-bit acceptance preserved.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** Debug + ASan; `python3 -m pytest tests/test_vssnap.py tests/test_slots_v2.py -q` and full `python3 -m pytest tests/ -q` green; **assert every existing v2 artifact's DIGS mask unchanged** (no behavior change proof).
- [ ] **Step 5: Tamper:** each coherence flip MUST reject; wrong payload length MUST reject. Restore.
- [ ] **Step 6: Commit.**

### Task 1: SURF pixel capture + atomic install-with-pixels — est. 2.5 person-days

**Files:**
- Create: `engine/src/snapshot/capture_surfaces.c` + `.h` (layer-2 vtable-only).
- Modify: `engine/src/renderer.h` (RendererSurfaceInstallSlot pixel fields; `validateStaticAssetCounts` vtable hook), `engine/src/gl_common/gl_common.c` + `.h` (extract `glCommon_uploadSurfaceRgbaTopDown` reused by `GLCommon_surfaceSetPixels`; upload inside `GLCommon_installSurfaceTable` after each FBO passes `glCheckFramebufferStatus` and BEFORE `glCommon_deleteSurfaceObjects`; failure destroys only the new table), `engine/src/gl/gl_renderer.c` (`glModernCreateSurfaceDepth` clear-to-1.0f; hook impl), `engine/src/gl_legacy/gl_legacy_renderer.c` + `engine/src/noop_renderer.c` (hook impls; noop records payloads), `engine/src/snapshot/capture_surfaces_meta.c` (disposition: stays for mode-0; shared slot-map logic factored), `engine/src/snapshot/install.c` (pixel-bearing install path; **`install_surfaces_meta` rejects mode-1 pixel payloads so metadata-only callers never silently drop pixels**), `engine/src/loop.c` (hook switching; **`saveStateWriteDigsAndSurfaceArtifacts` extension: iterate all set bits of `snapshot->digs->presentMask` via the canonical channel-name table shared with `vssnap_json_render.inc` — replacing the hardcoded `channelNames[13]`/loop/comma logic — emit the pixel-bearing SURF request (`0x1|0x2` + `capture_surfaces`), and add `has_pixels` + `pixel_sha256` per live slot in `.surf.json`; without this the DIGS[13] evidence never reaches the semantic comparator, which reads sidecars**), `engine/src/data_win.c` + `.h` (originalFontCount record).
- Create: `engine/tests/test_surface_restore.c`. Modify: `engine/CMakeLists.txt` (incl. hazard targets + the ASan linking rule).

**Interfaces:**
- Consumes: Task 0 schema; Phase 2 slot-structure restore. Produces: pixel-exact SURF round-trip; DIGS channel 13 pixel hashes; extended sidecar artifacts.

- [ ] **Step 1: Failing test:** vertically asymmetric patterns incl. application surface capture→dirty→restore→pixel memcmp exact; tombstones preserved; id sequence exact; count assertions fire on dynamic sprite/texture-page/font creation; **fault injection at alloc, FBO-status, AND upload failure points (test-local GL entry overrides) — old table fully intact and functional after each**; depth renderbuffers cleared to 1.0f.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green incl. extended sidecar validation.
- [ ] **Step 5: Tamper:** surfaceUploadPixels → asymmetric comparison MUST fail; drop tombstone → id-sequence MUST fail; skip depth clear → probe MUST fail. Restore each.
- [ ] **Step 6: Commit.**

### Task 2: RNDR chunk — renderer/GPU state — est. 2.5 person-days

**Prerequisite engine fix (own commit, first):** blend-state representation canonicalization — `glGpuSetBlendMode` stores GLenums while `glGpuSetBlendModeExt` stores GML `bm_*` into the same fields. Canonicalize on GML `bm_*` internally with correct initial values, converting to GLenums ONLY at the `glBlendFunc` call sites (`GLCommon_blendFactorToGL(...)` wrappers in BOTH gl and gl_legacy — storing raw `bm_*` into `currentSFactor/DFactor` and passing them straight to `glBlendFunc` is a silent `GL_INVALID_ENUM` trap). The `glGpuSetBlendModeExt` early-return must ALSO require `currentBlendMode == bm_complex` (today it checks only the 4 factors, so a transition from a non-complex mode with coincidentally matching factors never updates the tracked mode). **The renderer must also gain explicit `currentBlendEquation` tracking** (neither GLRenderer nor NoopRenderer has it today): initialized to the add equation, updated ONLY in `gpuSetBlendMode`/`gpuSetBlendEquation`, NEVER in `gpuSetBlendModeExt`, plus a `gpuGetBlendEquation` vtable getter so capture_render can serialize the equation as the independent persistent state it is. **EQUATION-RESET REJECTED (controller ruling on reference evidence): `gpu_set_blendmode_ext` must NEVER touch the blend equation** — reference GameMaker has `gpu_set_blendequation` as a separate API precisely because ext never touches equation state; YoYo bug #5496 confirms `gpu_set_blendmode_ext` never applied the subtract equation. Donor `obj_dancing_Draw_0.gml` (`gpu_set_blendmode(bm_subtract)` immediately followed by `gpu_set_blendmode_ext(bm_inv_dest_alpha, bm_dest_alpha)`) relies on persistent-equation semantics — resetting would diverge from the shipped game. Canonicalization must be **pixel-neutral by construction** (same GLenums reach GL before/after); the proof step below is a guard, not a gate.
**Files include the prerequisite fix scope:** `engine/src/gl_common/gl_common.c` + `.h` (`GLCommon_init` initial values; `GLCommon_blendModeTo*`/`blendFactorToGL` conversion correctness), `engine/src/gl/gl_renderer.c` + `.h`, `engine/src/gl_legacy/gl_legacy_renderer.c`, `engine/src/noop_renderer.c`.

**Files (RNDR proper):**
- Create: `engine/src/snapshot/capture_render.c` + `.h` (layer-2 vtable-mediated: drawColor/Alpha/Font/Halign/Valign, circlePrecision, gmlMatrices[5], currentShader, texFilter, canonical GML blend state incl. equation, colorWrite masks, alphaTest enable/ref, fog enable/color/range, depth-test/write/cull where GML-reachable, cameraCurrent, drawDepth, legacyTextureCoordinates).
- Modify: `engine/src/renderer.h` (getters `gpuGetFog`/`gpuGetAlphaTestRef`/`getDepthState`; `restoreRenderState` force-sync hook immune to early-return caches — MUST bypass `GLCommon_setTexFilter`-style early returns), the three renderer impls, `engine/src/snapshot/install.c` (**remove the `plan->installRenderState != nullptr` hard-reject as render-state install lands; explicit commit ordering, no OR: installSurfaces completes FIRST, then render state — including texFilter unconditionally re-applied across all restored surface textures via direct filter-parameter writes, bypassing the `GLCommon_setTexFilter` early-return — then transient batch/primitive/binding reset**; reject `drawDepth != 0` or `legacyTextureCoordinates`), `engine/src/loop.c` (wire callbacks: add `0x4` + `renderCallback = capture_render` to BOTH `saveStateCaptureSemanticIntoStaging` AND `saveStateWriteDigsAndSurfaceArtifacts` so channel 15 reaches `.digs.json` and the oracle comparator).
- Create: `engine/tests/test_render_state.c`. Modify: `engine/CMakeLists.txt`.

**Interfaces / policies:**
- Consumes: Task 0 RNDR schema + blend canonicalization. Produces: RNDR round-trip; DIGS channel 15.
- **currentShader policy:** capture HARD-FAILS on `currentShader != -1` at frame boundary (donor always pairs shader_set/reset within Draw events; custom uniforms/texture stages untracked). Consequently the only legal wire value is `-1` (or absence): decode/install treat any other value as corruption — there is no valid nonzero path to test, closing the policy/test contradiction.

- [ ] **Step 1: Failing tests:** (a) blend pixel-neutrality proof: draw-and-readback of the donor obj_dancing sequence (bm_subtract → ext → bm_normal) byte-identical before/after canonicalization, plus unit round-trips through both setters without unit confusion and the `GL_INVALID_ENUM` trap probe (raw bm_* must never reach glBlendFunc); (b) every representable RNDR field round-trips with non-default values; `currentShader != -1` hard-fails capture AND is rejected on decode/install; synthetic GL draw-and-readback pixel proof for blend modes/fog/alphaTest/colorWrite/texFilter/drawColor/matrices; force-sync not defeated by early-return caches (probe: same-valued restore after external GL mutation); nontrivial d3d → named hard-fail; nonzero drawDepth rejected.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement** (canonicalization commit first, pixel-neutrality proven, then RNDR).
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green.
- [ ] **Step 5: Tamper:** naive field-mutation restore → GL-state probe MUST fail; reverted blend canonicalization → round-trip probe MUST fail. Restore.
- [ ] **Step 6: Commit.**

### Task 3: Tilemap copy-on-write + rebind validation + persistent inactive-room oracle — est. 1.5 person-days

**Files:**
- Modify: `engine/src/vm_builtins.c` (**copy-on-write with inner-pointer guardrails**: `findTilemapData`/`findTileElement` return pointers into borrowed donor memory — COW must deep-copy the INNER cell data (tileData arrays), not just the shell struct, before any mutation; add `ensureOwnedTilemapData`/`ensureOwnedTileElement`-style helpers that expose the owning `RuntimeLayerElement*` so the pointer swap and `tilemapDataOwned`/`tileElementOwned` flip happen together. Mutation surfaces verified exhaustive in vm_builtins.c: `tilemap_set`, `tilemap_set_at_pixel` (tileData writes), `layer_tile_x`, `layer_tile_y` (RoomTile writes) — no others exist in this fork; `dataWin` stays strictly immutable; probe: borrowed mutation then donor bytes re-verified pristine).
- Modify: `engine/src/snapshot/install.c` (validate `tilemap.rebind` against donor: roomIndex/layerId/layer existence/tilesData presence, lazy-reloading the room payload via the existing `DataWin_loadRoomPayload` path when `!room->payloadLoaded` — consume, don't reimplement; malformed rebind rejected; never silently discard `wire->tile` when borrowed diverges), `engine/src/snapshot/capture_layers.c` (evidence side as needed).
- Create: `engine/tests/test_tilemap_persistent.c`. Modify: `engine/CMakeLists.txt`.

**Interfaces:**
- Consumes: Phase 2 room/persistent-room install. Produces: persistent-room tilemap oracle + rebind validation.

- [ ] **Step 1: Failing tests (four choreographies):** (a) borrowed tilemap mutated via tilemap_set → restore → visit correct AND leave+re-enter non-persistent room sees pristine donor tiles; (b) borrowed legacy tile mutated via layer_tile_x/y → restore → frame-N coordinates exact; (c) persistent room (`originalPersistent = true`) mutated → leave (lazy-unload) → capture while inactive → re-enter + mutate → restore to inactive snapshot → re-enter → frame-N cell survives; (d) malformed rebind rejected.
- [ ] **Step 2: Build + run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS** Debug + ASan; pytest green; gates green.
- [ ] **Step 5: Tamper:** remove COW from one surface → donor-pristine probe MUST fail; skip rebind validation → malformed probe MUST pass silently (red). Restore each.
- [ ] **Step 6: Commit.**

### Task 4: fps/fpsReal correctness + pixel oracle activation + tamper suite + baselines — est. 2 person-days

**Files:**
- Modify: `engine/src/snapshot/install.c` (rebase `fpsWindowStartFrame`/`fpsWindowStartNanos`/`fpsRealFrameStartNanos` at commit — covers BOTH in-process restore and cold-start install paths, using `gettime.h` `nowNanos()` in commit and the loop-passed anchors in `SemanticInstall_rebaseVirtualTimeRelease`), `engine/src/runner.c`, `engine/src/loop.c` (`captureScreenshot` generation-aware: two-`%d` pattern formats (generation, frame); single-`%d` backward compatible), `engine/src/cli/args.c`, `engine/src/snapshot/capture_time.c` (fps/fps_real/date/time observability verification per spec §12 rank 5 — capture_time.c already serializes fps/fpsReal; the work is rebase correctness + observability probes, not fresh serialization).
- Modify: `session/oracle_corpus.py` (pixel comparison ON; `--screenshot`/`--screenshot-at-frame` passing; PNG IEND verification; g0 vs g1 AND golden PNG comparison; **`--semantic-tamper` hook designed channel-generic — `(layer, channel, mutation)` parameterized — so the P5 full 13-control suite extends it without rewrite; the 4 P3 cases are its first instances**), `tests/test_pixel_oracle.py` (create), `tests/test_oracle_corpus.py`, `tools/gate_semantic.sh` (promote `mid-battle` → 8 entries).
- **Golden PNGs (new artifact class):** path `tests/corpus/golden/<entry>/endpoint.png`. **Provenance pinned:** goldens are captured from the **P1a uninterrupted reference lane (Release binary)**, never blindly from a semantic gen-1 run, and confirmed pixel-identical to semantic gen-0 before check-in. Required for the 4 pixel-active entries (mid-room-movement, mid-battle, demon-court, mode-transition); other entries MAY carry goldens, but entries WITHOUT a golden PNG skip PNG comparison (never fail). P1a-lane binding is additive and non-breaking: the 13/13 replay lane must stay green on entries with no golden PNG. Regeneration procedure documented in the corpus README (zero golden PNGs exist today — this task creates the class).

**Interfaces:**
- Produces: M3 gate evidence.

- [ ] **Step 1: Failing tests:** (a) rewind across a 1s window rollover → fps non-negative/finite (negative-fps regression probe); boundary-N restored values exact; virtualized channels byte-exact vs uninterrupted lane; fps/fpsReal excluded from uninterrupted-lane wall-clock equality per spec §11.4; cold-start path rebased too. (b) pixel oracle subset exact (mid-room-movement, mid-battle, demon-court, mode-transition); **boundary-N happy-path pixel verification explicit: gen-0 vs gen-1 `DIGS[13]` + `.surf.json` `pixel_sha256` equality at frame N** (the P1a screenshot never fires for frame N post-install) alongside endpoint N+C host PNG comparison; gen-0/gen-1 PNGs distinct in single-process runs; tamper controls: artifact-level (corrupt without rehash → decode rejection) AND comparator-level (valid re-encoded artifact: one surface pixel byte → DIGS[13] fail **at the capture boundary, not only endpoint**; surface absent → absence fail; persistent-inactive tilemap cell → fail; tombstone shift → fail).
- [ ] **Step 2: Run → FAIL** per convention.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** full pytest + gate_restore 13/13 + gate_engine_regression + gate_semantic 8/8 + ASan ctest. **Record baselines:** raw/compressed SURF sizes + surface-only capture/restore timings on file-mutating-event (3028 slots) and demon-court as early §15 D3-envelope evidence.
- [ ] **Step 5: Commit.**

---

## Schedule note (contrarian r1 finding, attribution corrected)

The original Phase-3 window lives in **spec §13** ("days 12-15", ~4 days) and predates the hardened scope; the master plan carries no calendar estimates. Task estimates above total ~10.5 person-days serial single-implementer plus per-task contrarian review cycles. Spec §13 is re-baselined by amendment in the same commit series; Phase 4 overlap posture unchanged — audio implementation does not start until M3.

## Phase 3 gate (M3)

Pixel-identical corpus subset; surface/tilemap tamper controls red on mutation AND absence; fps/time window validated per the honest split; regression + replay + semantic gates green; ASan ctest green; SURF size/latency baseline recorded. Contrarian review per task + whole-phase review.
