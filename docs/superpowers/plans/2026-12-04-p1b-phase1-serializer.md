# P1b Phase 1 — Serializer Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build the VSSNAP1 container, strict validation, identity-preserving object-graph encoder/decoder, and the full runner-state inventory serialization (instances/globals/statics, ds/buffer/mp pools, input/RNG/time, layers/basic tiles, INI) — capture only, no restore integration. Prove it with round-trip digests, re-encode byte equality, identity-behavior tests, and negative decode/capture suites.

**Architecture (three CMake layers — Neon subplan review #4: a single lib breaks snapdump/CTest linking once runner/GL/audio code joins):** (1) `butterscotch_vssnap` — ZERO engine/SDL/GL/audio deps: sha256.c, vssnap.c, digs.c, pure binary chunk schema + miniz; linked by snapdump, test_vssnap_container, and layer 2. (2) `butterscotch_snapshot_core` — runner/VM/pool/INI data model only; surface/render/audio capture+realize injected via function-pointer callbacks in CaptureRequest/InstallPlan; linked by butterscotch + runner-level CTests. (3) Backend adapters (capture_surfaces.c, capture_render.c, capture_audio.c — Phases 3/4; gui_panel.c goes in `engine/src/meta_ui/`, NOT src/snapshot/) — linked only into butterscotch + GL/audio integration tests. C SHA-256 at `engine/src/snapshot/sha256.c` (vendor has md5/sha1/miniz only — verified). Python container validator `session/vssnap.py`.

**Tech Stack:** C99, CMake/CTest, miniz (vendored) for per-chunk deflate, Python 3 + pytest.

**Spec:** §3 (container/graph), §4 (inventory), §11.2 (digest channels owned here), §13 Phase 1. Master plan rev3 Key Interfaces + Phase 1 row. Phase 0 spike graph design is the starting point (intern tables, cycle-safe encode, memcpy reals, reconstructed refcounts).

**Repos:** engine submodule branch `vs-p1b`; Annotated branch `p1b`. Donor artifacts never committed.

## Global Constraints

- Inherited from master plan: quiescent-boundary hard-assert list; IEEE-754 memcpy reals; non-finite legal in RVALUE_REAL, rejected only where schema requires finite; INT32+ASSET_TYPE_INSTANCE allowed; refcounts reconstructed never trusted; temp+fsync+rename writes; unknown chunk/version/duplicate/trailing-garbage/bad-ref = hard decode error.
- `tools/gate_engine_regression.sh` green after every task touching production code.
- NEVER modify existing tests/goldens/corpus/verification assets to pass.
- dsMap key-value pairs serialized in exact stb_ds table order (iteration order observable via ds_map_find_first/next — spec §4.7).
- Dynamic varNameMap/nextDynamicVarID serialized (spec §4.10); disabledObjects preserved-or-assert-empty (spec §4.5 amended row).
- VSSNAP1 validity = exact donor data.win hash + compatible semantic schema version (§3.4); data.win SHA-256 cached once at DataWin_parse **gated via `options.computeSha256` set true ONLY for the main data.win (loop.c:1370)** — ma_audio_system.c:977 calls DataWin_parse on audiogroup1.dat (167MB) + audiogroup2.dat (127MB); unconditional hashing would hash 294MB extra per audio-group load (Neon #13.3).
- **Build convention (every task):** C targets live in the Phase-0-configured tree. After adding/editing a target: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`. "Run → FAIL" for a new target means the build fails with "No rule to make target"; "Run → PASS" means `cmake --build engine/build-test --target <target> && ctest --test-dir engine/build-test -R <test_name> -V` → passed. Python tests: `python3 -m pytest tests/<file> -q` from the Annotated repo root. Production engine binary for gates: `bash tools/build_engine.sh` (Release `engine/build`, separate from build-test/build-asan).

## Review Focus

1. **Circular digest equality** — encoder and digest sharing an omission pass round-trip while dropping state. Re-encode byte equality + negative suites + identity-behavior tests break the circle.
2. **Silent feature drop** — unsupported active feature families (physics/particles/vertex buffers/open files/async/streams/d3d) must hard-fail capture with named diagnostics, never serialize-as-empty.
3. **Owner-token/identity drift** — BC17 owner tokens null-vs-u64, pointer-shaped legacy owners hard-fail (Phase 0 inventory names the cases).
4. **dsMap order loss** — hash-table iteration order is donor-visible; a sorted re-encode passes digests but breaks ds_map_find_first sequences.
5. **Refcount trust** — decoder accepting payload refcounts instead of reconstructing enables use-after-free on restore.


## Phase 0 carry-forward (final whole-branch review rulings, 2026-12-05)

Phase 0 (M0 spike gates) PASSED; final whole-branch review = Ready to merge, 0 Critical. The reviewer classified the 4 Important + 3 Minor findings below as forward-looking Phase-1 requirements (NOT Phase-0 merge blockers); they were parked, not fixed on the spike branch. These are binding Phase-1 work items — do not let them die with the Phase-0 workspace.

**Important (serializer-core design requirements):**
- **I1 — strict decoder resource hardening.** The spike legacy-array decoder allocates every row before consuming payload (spike_graph.c:919-944); a small crafted input can force quadratic allocation. Phase-1 strict decoder MUST: accumulate total cells before allocation, validate against a minimum-payload budget + explicit memory cap (or stream length+payload together), and enforce a hard max-allocation policy. Snapshot input is untrusted file data in production.
- **I2 — recursion depth bound.** Spike encode/decode/ownership-scan recurse with no depth limit (spike_graph.c:226-283,898-979,1037-1228); the inventory scanner already imposed SPIKE_INVENTORY_MAX_DEPTH (loop.c:1540-1543). Phase-1 MUST apply an explicit depth policy (or iterative traversal) to encode, decode, ownership scan, and all strict schema readers.
- **I3 — static-struct graph fixture.** f996 donor had zero non-null statics + empty struct registry; no pinned/staticParent/constructor-metadata fixture exists; lifecycle static-transfer evidence is synthetic and not integrated with the graph codec. Phase-1 MUST add, early, a graph fixture with pinned static parent/child structs, constructor metadata, staticParent sharing, and struct-valued static selfVars, then integrate it with the graph-derived census required by lifecycle (spec §3.3 / rank 1).
- **I4 — test portability/CI gating.** Donor/lifecycle spike tests use fork/waitpid/mkdtemp/unistd.h + macOS-only malloc/malloc.h, are registered unconditionally, and bake a Release binary path at configure time (CMakeLists.txt:1115-1209). Before these enter normal CI, put them behind an explicit CMake spike option + platform/feature detection; skip with a clear message when donor fixtures are absent, or port the process/allocator seams.

**Minor (contract / hygiene):**
- **M1 — owned-string mutation contract.** spike_graph_free frees only currently-visible owned-string slots (spike_graph.c:1394-1415); overwriting an owned-string slot without releasing it leaks. Phase-1 header MUST prohibit owned-string overwrite or require release-before-mutation, and show the correct pattern.
- **M2 — quarantine spike machinery.** loop.c carries ~1250 lines of flag-gated spike-only inventory/donor machinery (loop.c:1293-2543) plus a second hand-maintained VSPGRPH1 reader that can drift from spike_graph.c. Before Phase-1 schema work, extract/quarantine behind a spike-only compile option and replace the duplicate scanner with one shared strict schema reader.
- **M3 — inventory artifact consumer-quality.** Sparse alias_group_id, absent build provenance, registry-local stable_id are evidence-quality only. If reused: dense group ids or explicit function_id, build/commit/donor provenance, and the 1336/78 reconciliation arithmetic table.
- **T5 operator guard (Phase-1 follow-up).** The inventory CLI has no input≠output path guard — passing the same path to both flags truncates the donor dump after read. Add the cheap strcmp rejection when the spike flags are retained or generalized (reviewer: real operator hazard, artifact regenerable, spike-only today).

**Carried Phase-0 boundaries that become blocking Phase-1 follow-ups (from per-task triage):**
- Census completeness is constructor-provenance only (spike_lifecycle.h:46-51) → Phase-1 MUST derive census from the object graph / live-runner scan before production teardown relies on it.
- Struct-valued static selfVars restore order-dependently → Phase-1 two-pass install or explicit hard-fail for that shape.
- Legacy-array lane has no direct round-trip fixtures (donor is BC17/modern only) → add legacy fixtures before reusing that lane.
- Surface applicationSurfaceId restore is ordering-sensitive + destructive-before-fallible-rebuild → production restore must pass serialized id explicitly and use transactional/two-phase table replacement.
- Depth verdict §4 hard-fail contract (non-default d3d state, nonzero drawDepth, nonempty/recording/live D3DState.models, donor-scan changes) MUST be carried into the Phase-1 capture checklist as a hard-fail, never a silent reset. (Also: correct the bare-depth wording — obj_graysmemories_Step_0.gml:6 "Graysmemories depth:" is a singular debug label, not draw-order — when the verdict is copied into Phase-1 docs.)

---

### Task 1: SHA-256 + container codec + strict validation

**Files:**
- Create: `engine/src/snapshot/sha256.h/.c` (self-contained C99)
- Create: `engine/src/snapshot/vssnap.h/.c` (container: META header, chunk table, per-chunk SHA-256 over UNCOMPRESSED payload, miniz deflate, temp+fsync+rename writer, strict reader)
- Create: `engine/tests/test_vssnap_container.c`
- Modify: `engine/CMakeLists.txt` (layer-1 static lib `butterscotch_vssnap` from EXPLICIT source list — not glob; link miniz; butterscotch links it; CTest target; also route `tools/gate_restore.sh` through `tools/build_engine.sh` here — master-plan L20 assignment, Neon #13.1)
- Modify: `engine/src/data_win.c` + `data_win.h` (cache SHA-256 at parse behind `DataWinParserOptions.computeSha256`; additive field)
- Modify: `engine/src/loop.c` (set options.computeSha256=true for the main data.win parse only)

**Interfaces:**
- Produces: `VssnapWriter* vssnap_writer_create(const char* path, const VssnapMeta*)`, `vssnap_writer_add_chunk(w, fourcc, version, bytes, len)`, `vssnap_writer_commit(w)`; `VssnapReader* vssnap_reader_open(path)`, `vssnap_reader_chunk(r, fourcc, &bytes, &len, &version)`, validation error enum with named diagnostics. `sha256(bytes,len,out32)`.
- Consumes: vendored miniz; Phase 0 spike lessons.

- [ ] **Step 1: Failing test** `test_vssnap_container.c`: write 3-chunk container, read back, chunk bytes+SHA-256 match; negative cases each MUST return the named error: unknown chunk fourcc, unknown chunk version, duplicate chunk, trailing garbage, truncated deflate stream, bad chunk SHA-256, wrong donor hash, truncated file.
- [ ] **Step 2: Build+run → FAIL** (target missing).
- [ ] **Step 3: Implement** sha256 + container per spec §3.2 rules (explicit integer widths, little-endian, hashes over uncompressed payloads, compression never changes canonical bytes).
- [ ] **Step 4: Run → PASS:** `ctest --test-dir engine/build-test -R vssnap_container -V`.
- [ ] **Step 5: Regression + replay gates** (data_win.c/loop.c touched): `bash tools/gate_engine_regression.sh` → PASS AND `bash tools/gate_restore.sh` → 13/13 (master plan mandates the replay lane at EVERY engine-touching phase gate — Neon #13.2).
- [ ] **Step 6: Commit** (BOTH repos — gate_restore.sh routing lives in Annotated, Neon confirm N6b): engine `git commit -m "feat(p1b): VSSNAP1 container codec + SHA-256 + strict validation"`; Annotated `git add tools/gate_restore.sh && git commit -m "chore(p1b): route gate_restore through build_engine.sh"`. Also add fixture-export mode to test_vssnap_container (`--write-fixture <path>`) so Task 5 can produce tests/fixtures/p1b/container-sample.vssnap (Neon confirm N5).

### Task 2: Object-graph encoder/decoder (production)

**Files:**
- Create: `engine/src/snapshot/graph_encode.c`, `graph_decode.c`, `graph_internal.h`
- Create: `engine/tests/test_graph_roundtrip.c`
- Modify: `engine/CMakeLists.txt` (**CREATE layer-2 static lib `butterscotch_snapshot_core`** linking layer-1 `butterscotch_vssnap`; graph_encode/decode go in layer-2; test target links layer-2 — Neon confirm N3.1)

**Interfaces:**
- Produces: `GraphEncoder`/`GraphDecoder` over real engine types: instances (live/saved/struct/globalScope/static), GMLArray (type/shape/elements/owner token), GMLMethod (script codeIndex+boundInstanceId / builtin stable-id / unresolved name), strings (interned, ownership per-RValue), RValue full kind set + ownsReference/gmlStackType/assetRefType. Graph ids never addresses. Refcounts reconstructed from strong refs + registry/implicit refs; reconstruction failure = decode error.
- Consumes: Task 1 container; Phase 0 inventory hard-fail cases; engine rvalue.h/gml_array.h/gml_method.h/vm.h.

- [ ] **Step 1: Failing test:** hand-built cyclic/shared graphs (from Phase 0 fixtures, now on REAL engine types) + identity-behavior assertions (mutate through one ref, other sees it) + re-encode byte equality + refcount reconstruction checks + negative decode: dangling graph id, bad RValue flag combo, refcount mismatch, pointer-shaped legacy owner.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_graph_roundtrip` → "No rule to make target".
- [ ] **Step 3: Implement** production encoder/decoder (spike design promoted; builtin reverse lookup via VM registry, ambiguous/unknown builtins hard-fail).
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_graph_roundtrip && ctest --test-dir engine/build-test -R graph_roundtrip -V` → passed.
- [ ] **Step 5: Tamper-check:** break interning (deep-copy shared arrays) → identity-behavior test MUST fail → restore.
- [ ] **Step 6: Commit:** `git commit -m "feat(p1b): identity-preserving object graph encoder/decoder"`

### Task 3: Runner inventory capture — instances/globals/statics/VM state

**Files:**
- Create: `engine/src/snapshot/capture_runner.c` (INST chunk: instance registry order, self-vars, struct instances, globalScopeInstance, static structs + staticInitialized, dynamic varNameMap/nextDynamicVarID, disabledObjects; PLUS the §4 scalar/loop fields Neon #5.4 flagged missing: paused, appSurfaceEnabled/appSurfaceAutoDraw/usingAppSurface/applicationWidth/applicationHeight/oldApplicationWidth/oldApplicationHeight, score/lives/health, mpPotMaxrot/Step/Ahead/OnSpot, dateTimeLocal, mathEpsilon, collisionCompatibilityMode, guiWidth/guiHeight, currentCursor/cursorSprite/cursorSpriteSubimage, windowTitle, drawEnabled/forceDrawDepth/forcedDepth/applyOffsetForPrimitives, surfaceStack, asyncLoadMapId/eventDataMapId/asyncBufferNextRequestId/xboxAsyncIdCounter/nextCallLaterId, vmContext->actionRelativeFlag — embed the spec §4 S-verdict field checklist per chunk and assert every field covered)
- Create: `engine/tests/test_capture_instances.c`
- Modify: `engine/CMakeLists.txt` (capture_runner.c into layer-2 `butterscotch_snapshot_core`)

**Interfaces:**
- Produces: `capture_instances(Runner*, GraphEncoder*)` emitting INST chunk; quiescence hard-assert per master-plan list before capture.
- Consumes: Task 2 graph; runner.h/instance.h/vm.h layouts.

- [ ] **Step 1: Failing test:** capture a synthetic runner population (or donor replay fixture), decode, assert instance ORDER preserved, static values + staticInitialized bits exact, dynamic var ids round-trip, disabledObjects preserved; quiescence violation (active callframe) → named hard-fail.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_instances` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_instances && ctest --test-dir engine/build-test -R capture_instances -V` → passed.
- [ ] **Step 5: Commit.**

### Task 4: ds/buffer/mp-grid pools + INI + input/RNG/time + layers/basic tiles

**Files:**
- Create: `engine/src/snapshot/capture_pools.c` (DSCR: ds pools incl. tombstones + dsMap exact table order, buffers bytes/size/position/usedSize/alignment/type, mp grids), `capture_file.c` (FILE: currentIni/cachedIni/dirty), `capture_time.c` (TIME: logical time base, RNG lanes+index+entropy provenance), `capture_input.c` (INPT: keyboard/mouse/gamepad persistent state), `capture_layers.c` (ROOM partial: runtime layer order, basic tile state, views/cameras/backgrounds, **basic savedRoomStates capture for ALL initialized persistent rooms** — Phase 2 assumes it, Neon #5.4), `capture_vspc.c` (**VSPC chunk: dynamic capture-time SHA-256 audit digest of the 18 ds_player_info lineage cells** — master-plan L90, missing from all subplans per Neon #5.1)
- Create: `engine/tests/test_capture_pools.c`
- Modify: `engine/CMakeLists.txt` (capture_pools/file/time/input/layers/vspc into layer-2 `butterscotch_snapshot_core`)

**Interfaces:**
- Produces: per-chunk capture functions; DIGS channels for graph identity/statics/ds/buffers/mp-grids/RNG/INI/input/basic layers (spec §11.2 ownership P1).
- Consumes: Tasks 1-3.

- [ ] **Step 1: Failing test:** pool tombstone positions exact; dsMap iteration order round-trips (find_first/next sequence identical); buffer position/usedSize exact; INI dirty flag survives; RNG lane/index exact; layer order exact; savedRoomStates round-trip; VSPC digest matches recomputed lineage-cell hash; negative: active file_find/open handles → named hard-fail (verdict A). **Plus the 7-family negative-capture matrix (Neon #5.3):** active physics (physicsBody), particles (particleSystemPool/particleTypePool nonempty), vertex formats/buffers (vertexFormats/newVertexFormat/vertexBuffers nonempty), async buffer ops/xbox picker (asyncBufferGroupActive/asyncSaveLoadQueue/xboxAccountPickerPendingId), call_later (callLaterEntries nonempty), audio emitters/streams (audioEmitters/streams nonempty) — each MUST hard-fail capture with a named diagnostic (d3d covered in Phase 3 Task 2).
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_pools` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_pools && ctest --test-dir engine/build-test -R capture_pools -V` → passed.
- [ ] **Step 5: Commit.**

### Task 4b: Top-level capture pipeline — Runner_captureSemantic + META chunk

**Files:**
- Create: `engine/src/snapshot/capture_semantic.c` (`Runner_captureSemantic(Runner*, const CaptureRequest*) -> SemanticSnapshot*` — master-plan L100 interface, missing from all subplans per Neon #5.2; orchestrates quiescence hard-assert → per-chunk capture (INST/DSCR/FILE/TIME/INPT/ROOM/VSPC) → META header (schema version, donor hash, real width, capture frame/lane, feature flags) → VSSNAP1 writer commit; backend surface/audio callbacks NULL in Phase 1, injected Phases 3/4)
- Create: `engine/tests/test_capture_semantic.c`
- Modify: `engine/CMakeLists.txt` (layer-2 lib)

**Interfaces:**
- Produces: the single top-level capture entry later phases call; META chunk emission/validation; SemanticSnapshot detached representation consumed by Phase 2 install.
- Consumes: Tasks 1-4 chunk capturers.

- [ ] **Step 1: Failing test:** capture a donor replay fixture end-to-end → valid VSSNAP1 with META+all P1 chunks; reader validates; re-encode byte-equal; quiescence violation → named hard-fail before any chunk written.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_semantic` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_semantic && ctest --test-dir engine/build-test -R capture_semantic -V` → passed.
- [ ] **Step 5: Commit.**

### Task 5: snapdump tool + Python container validator + DIGS emitter

**Files:**
- Create: `engine/tools/snapdump.c` (renders chunks to JSON for inspection; JSON never authoritative)
- Create: `session/vssnap.py` (header/manifest/chunk-SHA-256 validation, called by SlotStore on commit in Phase 2)
- Create: `tests/test_vssnap.py`
- Create: `engine/src/snapshot/digs.c` (DIGS chunk: canonical digest inputs for the P1-owned channels; **operates on decoded chunk structs, NOT Runner* — keeps it in layer-1**, Neon confirm N3.1)
- Modify: `engine/CMakeLists.txt` (snapdump executable target OUTSIDE src glob, **links layer-1 `butterscotch_vssnap` ONLY — never layer-2/3**, Neon confirm N3.1)

**Interfaces:**
- Produces: `snapdump <file.vssnap> [--chunk FOURCC]` → JSON on stdout; `session.vssnap.validate(path) -> VssnapManifest` raising on any §3.2 violation; DIGS emitter.
- Consumes: Tasks 1-4.

- [ ] **Step 1: Failing tests:** snapdump renders a known container (golden JSON comparison); Python validator accepts valid container, rejects each negative case from Task 1 with named errors; DIGS digests stable across re-encode.
- [ ] **Step 2: Run → FAIL:** `python3 -m pytest tests/test_vssnap.py -q` → import errors (module missing); `cmake --build engine/build-test --target snapdump` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `python3 -m pytest tests/test_vssnap.py -q` → green; `cmake --build engine/build-test --target snapdump test_vssnap_container && ./engine/build-test/test_vssnap_container --write-fixture tests/fixtures/p1b/container-sample.vssnap && ./engine/build-test/snapdump tests/fixtures/p1b/container-sample.vssnap` → golden JSON match (fixture exported via the --write-fixture mode added in Task 1 Step 6, Neon confirm N5; committed as a test asset — NOT a golden/corpus modification).
- [ ] **Step 5: Full suite + regression gate:** `python3 -m pytest tests/ -q` → all green (114 existing + new); `bash tools/gate_engine_regression.sh` → PASS.
- [ ] **Step 6: Commit** (both repos: engine lib/tool; Annotated session/vssnap.py + tests).

---

## Phase 1 gate (M1)

`ctest --test-dir engine/build-test -V` all green; `python3 -m pytest tests/ -q` all green; snapdump renders any captured chunk set; round-trip + re-encode + negative decode + negative capture suites (incl. 7-family matrix) pass; `bash tools/gate_engine_regression.sh` PASS; `bash tools/gate_restore.sh` 13/13 (replay lane RUN, not just "untouched" — Neon #13.2). Contrarian review per task; whole-phase review at gate.
