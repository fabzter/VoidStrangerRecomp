# P1b Phase 1 — Serializer Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.
> **Revision 2 (2026-12-06):** reconciles the agy/Neon pre-execution plan review (14 findings, 4 P0). Full review: `/tmp/p1b-phase1-plan-review.md`. Every Phase-0 carry-forward item is now wired into a concrete task step (see the cross-reference matrix at the M1 gate). Do NOT execute the revision-1 task list.

**Goal:** Build the VSSNAP1 container, strict validation, identity-preserving object-graph encoder/decoder, and the full runner-state inventory serialization (instances/globals/statics, ds/buffer/mp pools, input/RNG/time, layers/tiles, INI) — capture only, no restore integration. Prove it with round-trip digests, re-encode byte equality, identity-behavior tests, a **live-Runner independent comparator + per-field tamper harness** (breaks the capture-omission circle), and negative decode/capture suites.

**Architecture (three CMake layers — revised per review finding #3 to kill the layer-1/layer-2 parser deadlock):**
1. `butterscotch_vssnap` — **ZERO engine/SDL/GL/audio deps.** Contains: `sha256.c` (init/update/final + one-shot), `vssnap.c` (container reader/writer), **pure C99 POD wire-schema structs (`vssnap_wire.h`) + ONE shared strict binary parser/writer for every chunk**, `digs.c` (DIGS over decoded wire structs), and a JSON formatter. Linked by `snapdump`, `test_vssnap_container`, and layer 2. **Both snapdump and layer-2 share this single parser — no second hand-maintained reader (avoids repeating Phase-0 M2).**
2. `butterscotch_snapshot_core` — **purely the `Runner*/VMContext*/Instance* <-> VssnapWire*` adapter** (`graph_encode.c`, `graph_decode.c`, `capture_*.c`). Compiles ONLY `src/snapshot/*.c` (zero duplicate engine `.c` files). Surface/render/audio capture+realize injected via function-pointer callbacks in CaptureRequest/InstallPlan. Linked by butterscotch + runner-level CTests. A **test-only link helper** provides the engine-model closure + link stubs (physics/box2d etc.) for layer-2 CTests.
3. Backend adapters (`capture_surfaces.c`, `capture_render.c`, `capture_audio.c` — Phases 3/4; `gui_panel.c` in `engine/src/meta_ui/`, NOT src/snapshot/) — linked only into butterscotch + GL/audio integration tests.

C SHA-256 at `engine/src/snapshot/sha256.c` (vendor has md5/sha1/miniz only — verified). Python container validator `session/vssnap.py`. **miniz is extracted into its own `butterscotch_miniz` STATIC target** (review #7: it is currently `target_sources` into butterscotch, NOT a linkable target).

**Tech Stack:** C99, CMake/CTest, miniz (vendored) for per-chunk deflate, Python 3 + pytest.

**Spec:** §3 (container/graph), §4 (inventory), §11.2 (digest channels owned here), §13 Phase 1. Master plan rev3 Key Interfaces + Phase 1 row. Phase 0 spike graph design is the starting point (intern tables, cycle-safe encode, memcpy reals, reconstructed refcounts) — **but see "Phase 0 proof limits" below: the spike did NOT exercise real structs/statics/builtin-methods/legacy-arrays/live-Instance, so those are NEW work here, not "promoted".**

**Repos:** engine submodule branch `vs-p1b` (from vs-harness@6c1f50a); Annotated branch `p1b`. Donor artifacts never committed.

## Global Constraints

- Inherited from master plan: quiescent-boundary hard-assert list (**all 16 predicates, review #6**); IEEE-754 memcpy reals; non-finite legal in RVALUE_REAL, rejected only where schema requires finite (**enumerated required-finite list, review #12**); INT32+ASSET_TYPE_INSTANCE allowed; refcounts reconstructed never trusted; temp+fsync+rename writes (**unique temp name + failure unlink + parent-dir fsync + non-POSIX guards, review #7**); unknown chunk/version/duplicate/trailing-garbage/bad-ref = hard decode error.
- `tools/gate_engine_regression.sh` green after **every** task touching code linked into butterscotch (review #11: Tasks 2/3/4/4b must run it, not just 1/5).
- NEVER modify existing tests/goldens/corpus/verification assets to pass.
- **Canonical serialization order pinned for EVERY map (review #8):** dsMap key-value pairs in exact stb_ds `[0..shlen-1]` table order (iteration observable via ds_map_find_first/next); `selfVars` sorted ascending varID (documented 0-donor-ref assumption for struct_get_names/instance_get_names — verified 0 hits in tree/gml); `tileLayerMap` sorted ascending depth; `disabledObjects` sorted lexicographically by key; dynamic `varNameMap` filtered `varId >= baseDynamicVarID` (recomputed from dataWin->vari) sorted ascending varId with strict uniqueness/range decode checks; `IniFile` in exact `sections[]`/`keys[]` array order (no sort/re-parse).
- Dynamic varNameMap/nextDynamicVarID serialized (spec §4.10); disabledObjects preserved-or-assert-empty (spec §4.5 amended row).
- VSSNAP1 validity = exact donor data.win hash + compatible semantic schema version (§3.4); data.win SHA-256 cached once at DataWin_parse **gated via `options.computeSha256` set true ONLY for the main data.win (loop.c:2626 — refreshed offset, review #11)** — ma_audio_system.c:977 + al_audio_system.c:1359 keep default false (audiogroup hashing would add 294MB per load). **Streaming hash (init/update/final) when `wholeFileData == nullptr` under per-chunk load, with fseek rewind (review #7).**
- **Build convention (every task):** C targets live in the Phase-0-configured tree. After adding/editing a target: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`. "Run → FAIL" for a new target means the build fails with "No rule to make target"; "Run → PASS" means `cmake --build engine/build-test --target <target> && ctest --test-dir engine/build-test -R <test_name> -V` → passed. Python tests: `python3 -m pytest tests/<file> -q` from the Annotated repo root. Production engine binary for gates: `bash tools/build_engine.sh` (Release `engine/build`, separate from build-test/build-asan).
- **ASan/leaks coverage (review #11):** at M1, run `engine/build-asan` CTests (no detect_leaks on macOS arm64) + `leaks --atExit` on plain Debug binaries for ALL negative-decode tests (failed-mid-decode cleanup paths in vssnap.c/graph_decode.c).

## Review Focus

1. **Capture-omission circle (review #3):** re-encode byte equality proves only codec invertibility on the already-serialized subset — a dropped Runner field passes capture→decode→DIGS, re-encode==encode, and DIGS parity 100% green. **Break it with a live-Runner* independent comparator (layer-2 test) + per-field tamper harness: mutate every serialized Runner/VMContext/Instance/pool field on Runner* one at a time, assert captured chunk bytes AND DIGS change.**
2. **Silent feature drop:** unsupported active feature families (physics/particles/vertex buffers/open files/async/streams/d3d/fmod) must hard-fail capture with named diagnostics, never serialize-as-empty. **Predicates must use correct idle sentinels and cover all fields (review #5).**
3. **Owner-token/identity drift:** BC17 owner tokens null-vs-u64, pointer-shaped legacy owners hard-fail (Phase 0 inventory names the cases).
4. **dsMap order loss:** hash-table iteration order is donor-visible; a sorted re-encode passes digests but breaks ds_map_find_first sequences. **Test must scramble order via ds_map_delete (swap-remove), not just insert a,b,c (review #8).**
5. **Refcount trust:** decoder accepting payload refcounts instead of reconstructing enables use-after-free on restore. **Reconstruction is GLOBAL across INST+DSCR+ROOM with correct registry refs (review #2).**
6. **Cross-chunk identity (review #2):** objects shared/owned across INST/DSCR/ROOM must resolve through a snapshot-wide intern table; per-chunk closure or inline cross-chunk REF_DEF is a defect.

## Phase 0 proof limits (review #4 — do NOT overclaim)

The f996 donor slice had **0 real structInstances, 0 staticStructs, 0 builtin-methods, 0 legacy-arrays** (`donor-slice-run.log`: `structs=0 statics=0`; the `structs=1` count was globalScopeInstance). Live room `Instance*` were **flattened to synthetic arrays** (loop.c:2355-2389), discarding ~45 fields; `spike_graph.c:459` hard-fails `collisionCells != nullptr` (rejects every live room instance). Builtin methods are unimplemented (hard-fail) and 78 alias groups share BuiltinFunc pointers (unresolvable by pointer). Decoded non-owning RVALUE_STRING points into freed internedStrings (UAF on snapshot free). **Therefore Phase 1 must NEWLY exercise: real structInstances, pinned staticParent chains, struct-valued static selfVars, unique+aliased+unknown builtin methods, null-owner legacy arrays, live-room Instance with non-null collisionCells, and a string-lifetime rule.** The spike's intern-table/cycle-safe/memcpy/reconstructed-refcount design is the starting point, not a proven complete codec.

## Phase 0 carry-forward — WIRED (cross-reference matrix at M1 gate)

Every item below is assigned to a concrete task step. Items belonging to Phases 2/3 are copied into those subplans (see matrix).

- **I1** strict decoder resource hardening → Task 1 (container uncompressed-size cap) + Task 2 (total-cell accumulation + memory cap + overflow-safe growth; fix signed-int32 doubling UB).
- **I2** recursion depth bound → Task 2 (VSSNAP_MAX_GRAPH_DEPTH on encode/decode/ownership-scan + deep-nesting negative test).
- **I3** static-struct graph fixture → Task 2 (pinned staticParent/constructor/struct-valued-static fixture) + Task 3 (runner static-table integration).
- **I4** test portability/CI gating → Task 0 (ENABLE_P1B_SPIKES + APPLE/POSIX gates).
- **M1** owned-string mutation contract → Task 2 (header contract + setter helper or read-only decoded graph).
- **M2** quarantine spike machinery → Task 0 (move to spike_cli.c under ENABLE_P1B_SPIKES, drop duplicate VSPGRPH1 reader).
- **M3** inventory artifact consumer-quality → Task 0 (retire as Phase-0 evidence OR upgrade) + Task 2 (builtin identity by NAME not ordinal).
- **T5** operator guard (input≠output) → Task 0 (realpath/stat st_dev+st_ino, not strcmp).
- **B1** graph-derived array/method census → Task 2/3 (live-runner graph walker API) + Phase 2 Task 1 (teardown calls it).
- **B2** struct-valued static selfVars order → Task 2 (two-pass shell-allocate then populate) + Phase 2 Task 1.
- **B3** legacy-array round-trip fixtures → Task 2 Step 1 (null-owner jagged 2D: empty rows, uneven lengths, cross-row cycle).
- **B4** applicationSurfaceId restore ordering/atomicity → Phase 2 Task 4 + Phase 3 Task 1 (explicit id arg + two-phase table build/swap). NOT Phase 1 (capture-only).
- **B5** depth §4 d3d hard-fail → Task 4 (export VMBuiltins_hasNontrivialD3DState + test scalars/drawDepth/models) + depth-verdict.md bare-depth wording fix.

---

### Task 0: Quarantine & gate Phase 0 spike code (NEW — review #1, I4/M2/M3/T5)

**Files:**
- Create: `engine/src/snapshot/spike_cli.c` (move the ~1,251 lines of flag-gated inventory/donor machinery out of `loop.c:1293-2543` + call sites `loop.c:2644-2650, 3853-3858`).
- Modify: `engine/CMakeLists.txt` (gate spike targets/sources behind `-DENABLE_P1B_SPIKES=OFF` default + `APPLE`/POSIX feature checks; remove `target_sources(butterscotch PRIVATE src/snapshot/spike_graph.c)` at :284 from the default build; spike donor/lifecycle tests skip with a clear message when fixtures absent or non-POSIX).
- Modify: `engine/src/loop.c` (remove the duplicate hand-maintained VSPGRPH1 reader at :1293-1770; spike CLI uses the shared decoder or is retired).
- Modify: `engine/src/cli/args.c` (spike flags only parsed under ENABLE_P1B_SPIKES; **input≠output guard via realpath/stat st_dev+st_ino**, not strcmp — review T5).
- Decide: `out/p1b-spike/builtin-owner-inventory.json` — **retire as Phase-0 evidence** (default) OR upgrade schema (dense alias ids, build/commit/donor provenance, arithmetic table `77*2+1*3=157` aliased names / `1336-79=1257` unique funcs). Task 2 uses builtin NAME, not ordinal stable_id.

**Steps:**
- [ ] **Step 1: Failing check:** with `-DENABLE_P1B_SPIKES=OFF` (default), `ctest --test-dir engine/build-test` must NOT execute spike donor/lifecycle binaries; `nm butterscotch | grep spike` shows no spike symbols in the default build. Currently they run unconditionally → FAIL.
- [ ] **Step 2: Implement** the quarantine + gates + path guard.
- [ ] **Step 3: Run → PASS:** default build has no spike code; `-DENABLE_P1B_SPIKES=ON` on macOS still builds+runs the spikes (regression: `gate_engine_regression.sh` PASS). Non-POSIX configure skips spikes with a message.
- [ ] **Step 4: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (loop.c/args.c/CMake touched).
- [ ] **Step 5: Commit:** `git commit -m "refactor(p1b): quarantine Phase 0 spike code behind ENABLE_P1B_SPIKES, drop duplicate reader, add path guard"`.

### Task 1: SHA-256 + container codec + strict validation

**Files:**
- Create: `engine/src/snapshot/sha256.h/.c` (self-contained C99; **`sha256_init/update/final` AND one-shot `sha256(bytes,len,out32)`** — review #7 streaming).
- Create: `engine/src/snapshot/vssnap_wire.h` (pure C99 POD wire structs for META/GRPH/INST/DSCR/FILE/TIME/INPT/ROOM/VSPC/DIGS — zero engine headers) + `vssnap.h/.c` (container: **UTF-8 JSON preamble per spec §3.2 (magic "VSSNAP1\0", header_len u32, header JSON, chunk_count u32, directory[fourcc,schema_version,flags,uncompressed_size,compressed_size,sha256,offset], payloads) SEPARATE from the binary META chunk**; ONE shared strict parser/writer; miniz deflate; temp+fsync+rename writer with unique temp name + failure unlink + parent-dir fsync + non-POSIX guards).
- Create: `engine/tests/test_vssnap_container.c` (**`--write-fixture <path>` mode here in Step 1/3/4, NOT buried in Commit — review #11**; deterministic fixed provenance strings in VssnapMeta for reproducible golden — review #14).
- Modify: `engine/CMakeLists.txt` (**extract `add_library(butterscotch_miniz STATIC vendor/miniz/*.c)` preserving MINIZ_NO_ARCHIVE_APIS MINIZ_NO_STDIO + -w**, linked by butterscotch AND butterscotch_vssnap; layer-1 `butterscotch_vssnap` from EXPLICIT source list; CTest target).
- Modify: `engine/src/data_win.c` + `data_win.h` (cache SHA-256 at parse behind `DataWinParserOptions.computeSha256`; **stream 128KB chunks + fseek rewind when wholeFileData==nullptr**, hash directly when mapped — review #7).
- Modify: `engine/src/loop.c` (set options.computeSha256=true for the main data.win parse only, at **loop.c:2626**).
- Modify (Annotated): `tools/gate_restore.sh` (route through `tools/build_engine.sh` — master-plan L20, Neon #13.1; **its own Modify entry, cross-repo — review #7**).

**Interfaces:**
- Produces: `VssnapWriter* vssnap_writer_create(path, const VssnapMeta*)`, `vssnap_writer_add_chunk(w, fourcc, version, bytes, len)`, `vssnap_writer_commit(w)`; `VssnapReader* vssnap_reader_open(path)`, `vssnap_reader_chunk(r, fourcc, &bytes, &len, &version)`; validation error enum with named diagnostics; `sha256_init/update/final` + `sha256(bytes,len,out32)`.
- Consumes: butterscotch_miniz; Phase 0 spike lessons.

**Steps:**
- [ ] **Step 1: Failing test** `test_vssnap_container.c`: write 3-chunk container (≥1 deflated + ≥1 uncompressed), read back, chunk bytes+SHA-256 match; `--write-fixture` exports a deterministic container. Negative cases each MUST return the named error: unknown chunk fourcc, unknown chunk version, duplicate chunk, trailing garbage, truncated deflate stream, bad chunk SHA-256, wrong donor hash, truncated file, **bad magic, truncated/invalid-UTF-8/non-object JSON header, chunk_count==0 / missing required META, unknown flags bits, overlapping/out-of-order/gap/overflowing directory offset+compressed_size, compressed_size!=uncompressed_size when uncompressed, deflate bomb (uncompressed_size > VSSNAP_MAX_CHUNK_UNCOMPRESSED_BYTES cap OR decompressed byte count != uncompressed_size), real_width!=8, incompatible semantic major version** (review #10).
- [ ] **Step 2: Build+run → FAIL** (target missing).
- [ ] **Step 3: Implement** sha256 + container per spec §3.2 (explicit integer widths, little-endian, hashes over UNCOMPRESSED payloads, compression never changes canonical bytes; strict contiguous non-overlapping payload offsets; JSON-header↔binary-META cross-field equality enforced at Task 4b).
- [ ] **Step 4: Run → PASS:** `ctest --test-dir engine/build-test -R vssnap_container -V`; `./engine/build-test/test_vssnap_container --write-fixture tests/fixtures/p1b/container-sample.vssnap` produces a deterministic fixture.
- [ ] **Step 5: Regression + replay gates** (data_win.c/loop.c touched): `bash tools/gate_engine_regression.sh` → PASS AND `bash tools/gate_restore.sh` → 13/13 (replay lane RUN — Neon #13.2).
- [ ] **Step 6: Commit** (BOTH repos): engine `git commit -m "feat(p1b): VSSNAP1 container codec + SHA-256 + strict validation"`; Annotated `git add tools/gate_restore.sh tests/fixtures/p1b/container-sample.vssnap && git commit -m "chore(p1b): route gate_restore through build_engine.sh + container fixture"`.

### Task 2: Object-graph encoder/decoder (production) — snapshot-wide identity

**Files:**
- Create: `engine/src/snapshot/graph_encode.c`, `graph_decode.c`, `graph_internal.h` (layer-2 adapter; wire structs live in layer-1 vssnap_wire.h).
- Create: `engine/tests/test_graph_roundtrip.c`.
- Modify: `engine/src/gml_method.h` + `engine/src/vm.c` (**add `const char* builtinName` to GMLMethod, populated at creation vm.c:2739** — review #4 option (b), ruling R4).
- Modify: `engine/CMakeLists.txt` (layer-2 `butterscotch_snapshot_core` linking layer-1; **test-only link helper for engine-model closure + physics/box2d stubs**; test target links layer-2 + helper).

**Interfaces:**
- Produces: `GraphEncoder`/`GraphDecoder` over real engine types. **Snapshot-wide intern tables (dense strings[]/arrays[]/methods[]/structs[]/instances[]) built BEFORE emitting chunk bytes; emitted as a dedicated GRPH chunk written LAST.** INST roots / DSCR pool entries / ROOM savedRoomStates emit pure `(kind, graph_id)` references — **never inline REF_DEF across chunks** (review #2, ruling R2). RValue full kind set + ownsReference/gmlStackType/assetRefType. Graph ids never addresses.
- **Refcounts reconstructed ONCE globally across INST+DSCR+ROOM** from strong refs + registry/implicit refs: **+1 per structInstances entry, +0 for staticStructs[i] and staticParent, 0 registry ref for globalScopeInstance** (review #2; Phase-0 donor walker double-counted statics — masked by f996 structs=0). Reconstruction failure = decode error.
- **Builtin methods encoded by canonical UTF-8 NAME** (not build-local ordinal), validated against vmContext->builtinMap on decode; aliased (78 groups) + unknown pointers hard-fail with negative tests (ruling R4).
- **Decoded non-owning RVALUE_STRING lifetime rule (ruling R5):** strings pointing into dataWin->strg stored as strg index; non-strg strings promoted to ownsReference=true / arena transfer before SemanticSnapshot free (no UAF).
- **Live-room Instance encoding:** strip the `collisionCells != nullptr` rejection; **drop spatialGridDirty + lastCollisionQueryId from the wire schema** (spec §4.9 verdict D, derived); encode the full ~45 instance fields (coords/flags/motion/path/alarms/timeline/sprite/depth/layer), not a synthetic flattened array (review #4).
- **Resource hardening (I1):** accumulate total legacy-row cells BEFORE allocation, validate against minimum-payload budget + explicit memory cap; overflow-safe growth (fix signed-int32 `newCap *= 2` UB). **Depth bound (I2):** VSSNAP_MAX_GRAPH_DEPTH on encode/decode/ownership-scan (or iterative traversal).
- **Owned-string mutation contract (M1):** header prohibits owned-string overwrite OR requires release-before-mutation; show the correct pattern (or read-only decoded graph + setter helper).
- **Two-pass static selfVars (B2):** shell-allocate all static structs, then populate selfVars (forward static-to-static refs resolve).
- **Live-runner graph walker API (B1):** expose reachable arrays/methods census from the object graph (not constructor-provenance) — consumed by Phase 2 teardown.
- Consumes: Task 1 container + wire structs; Phase 0 inventory hard-fail cases; engine rvalue.h/gml_array.h/gml_method.h/vm.h.

**Steps:**
- [ ] **Step 1: Failing test:** hand-built cyclic/shared graphs on REAL engine types + identity-behavior assertions (mutate through one ref, other sees it) + re-encode byte equality + global refcount reconstruction checks. **NEW fixtures (review #4/#1, I3/B3): non-empty structInstances; pinned staticParent parent/child chains + constructorCodeIndex; struct-valued static selfVars (two-pass); unique + aliased + unknown builtin methods; null-owner jagged 2D GML_LEGACY_ARRAY (empty rows, uneven lengths, cross-row cycle); live-room Instance with non-null collisionCells.** **Cross-chunk sharing test (review #2): array weakly referenced in INST, strongly owned in DSCR ds_list, also referenced in ROOM savedRoomStates[r].** Negative decode: dangling graph id, bad RValue flag combo, **weak-only closure (reconstructed refCount==0 on non-pinned object)**, pointer-shaped legacy owner, **deep-nesting > VSSNAP_MAX_GRAPH_DEPTH, legacy-row alloc bomb > memory cap, bool byte/int32 outside {0,1}, embedded NUL in C-string** (review #12).
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_graph_roundtrip` → "No rule to make target".
- [ ] **Step 3: Implement** production encoder/decoder (snapshot-wide intern, GRPH-last, pure refs, global closure, builtin-name identity, string-lifetime rule, resource hardening, two-pass statics, graph walker).
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_graph_roundtrip && ctest --test-dir engine/build-test -R graph_roundtrip -V` → passed.
- [ ] **Step 5: Tamper-check:** break interning (deep-copy shared arrays) → identity-behavior test MUST fail → restore. **Per-field tamper (review #3): mutate a serialized field on Runner*, assert chunk bytes change.**
- [ ] **Step 6: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (gml_method.h/vm.c touched).
- [ ] **Step 7: Commit:** `git commit -m "feat(p1b): identity-preserving object graph encoder/decoder, snapshot-wide intern + global refcount closure"`.

### Task 3: Runner inventory capture — instances/globals/statics/VM state

**Files:**
- Create: `engine/src/snapshot/capture_runner.c` (INST chunk: instance registry order, self-vars, struct instances, globalScopeInstance, static structs + staticInitialized, dynamic varNameMap/nextDynamicVarID, disabledObjects; **currentArrayOwner serialized as 9-byte null|u64 token — ruling R6, NOT asserted null**; PLUS the §4 scalar/loop fields Neon #5.4 + review #5 flagged: paused, appSurface* family, applicationWidth/Height/old*, score/lives/health, mpPot*, dateTimeLocal, mathEpsilon, collisionCompatibilityMode, guiWidth/Height, currentCursor/cursorSprite/cursorSpriteSubimage, windowTitle, drawEnabled/forceDrawDepth/forcedDepth/applyOffsetForPrimitives, surfaceStack (**sentinel -1**), asyncLoadMapId/eventDataMapId/asyncBufferNextRequestId/xboxAsyncIdCounter/nextCallLaterId, **osType, debugMode, freeCamPanX/Y/Zoom, applicationSurfaceId, audioOutputSuppressed (assert false), observedRandomizeSeeds (assert empty), currentIniPath/cachedIniPath, gameStartFired, frameCount, nextInstanceId, pendingRoom, currentRoomIndex, currentRoomOrderPosition, backgroundColor, drawBackgroundColor, viewsEnabled, tileLayerMap, nextLayerId, nextLayerDrawOrder, defaultCameras, userCameras, surfaceCamera, guiCamera, deltaTime, gameSpeedOverride, fps, fpsReal, initialRandomSeed, randomizeEntropyEnabled**). **lastMusicInstance/requestedMasterGain explicitly deferred to Phase 4 AUDI (documented, not silently skipped).**
- Create: `engine/tests/test_capture_instances.c`.
- Modify: `engine/CMakeLists.txt` (capture_runner.c into layer-2).

**Interfaces:**
- Produces: `capture_instances(Runner*, GraphEncoder*)` emitting INST chunk (pure graph refs); **all 16 master-plan quiescence predicates hard-asserted before capture** (review #6: exception, parkedException, shouldExit, inGuiPass, savearefBalance, deferInstanceDepthChanges, deferredInstanceDepthChanges, pendingWorkingDirectory, pendingLaunchParameters, pendingRoom, eventDispatchInstances, active callframe, + the Phase-0 5). **currentArrayOwner is NOT a quiescence predicate (serialized instead).** **destroyed-instance inconsistency at boundary = hard-fail (spec §4.9).**
- Consumes: Task 2 graph; runner.h/instance.h/vm.h layouts.

**Steps:**
- [ ] **Step 1: Failing test:** capture a synthetic runner population (or donor replay fixture), decode, assert instance ORDER preserved, static values + staticInitialized bits exact, dynamic var ids round-trip (with baseDynamicVarID split + uniqueness/range checks), disabledObjects preserved, **currentArrayOwner token round-trips (non-null case)**; **each of the 16 quiescence predicates has a negative case → named hard-fail** (review #6); destroyed-instance inconsistency → hard-fail.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_instances` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_instances && ctest --test-dir engine/build-test -R capture_instances -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS.
- [ ] **Step 6: Commit.**

### Task 4: ds/buffer/mp-grid pools + INI + input/RNG/time + layers/tiles + unsupported-family hard-fails

**Files:**
- Create: `engine/src/snapshot/capture_pools.c` (DSCR: **all 6 ds pools named explicitly — dsList/dsQueue/dsStack/dsPriority/dsGrid/dsMap** (review #5); dsList/Queue/Stack/Priority/Grid tombstones via `freed` flag; **dsMapPool has NO freed flag — nullptr = empty-or-destroyed, append-only** (review #5, vm_builtins.c:5022); dsMap exact stb_ds table order; buffers bytes/size/position/usedSize/alignment/type with invariants; mp grids), `capture_file.c` (FILE: currentIni/cachedIni/dirty, exact IniFile array order), `capture_time.c` (TIME: logical time base, RNG lanes+index+entropy provenance), `capture_input.c` (INPT: keyboard/mouse/gamepad persistent state), `capture_layers.c` (ROOM: runtime layer order, **FULL tileElement + tilemapData (flat integer arrays) — ruling R7, avoids P1/P3 schema break**, views/cameras/backgrounds, **savedRoomStates for ALL initialized persistent rooms**; **every RuntimeLayerElementType enumerated (Background=1/Instance=2/Sprite=4/Tilemap=5/Tile=7); borrowed elements encode (roomIndex,layerId,elementIndex) rebind identity; dead RuntimeLayerElement.instanceId checked for liveness per runner.h:248, not naive membership hard-fail** — review #13), `capture_vspc.c` (**VSPC v1 wire contract pinned — review #9, see below**).
- Modify: `engine/src/audio_system.h` (**add `bool (*hasActiveStreams)(const AudioSystem*)` to AudioSystemVtable; Noop default false; MaAudioSystem scans streams[].active** — review #5: streams lives in layer-3 MaAudioSystem, unreachable from layer-2 otherwise).
- Modify: `engine/src/vm_builtins.c` (**export `bool VMBuiltins_hasNontrivialD3DState(const Renderer*, const char** outReason)`** checking mode/hidden/write/cull/perspective != defaults OR renderer->drawDepth != 0.0f OR arrlen(models)>0 OR recording/non-freed model payload — review #5/B5; D3DState is file-private).
- Create: `engine/tests/test_capture_pools.c`.
- Modify: `engine/CMakeLists.txt` (capture_pools/file/time/input/layers/vspc into layer-2).

**VSPC v1 wire contract (review #9, ruling — pinned so C and Python agree):**
- Payload: `uint8_t present` + `uint8_t sha256[32]`. `present=0` → no obj_inventory in live/saved rooms, 32 zero digest bytes. `present=1` → exactly one obj_inventory with live 23×4 ds_player_info resolved via VARI name. **>1 obj_inventory instance, or freed/wrong-size grid → hard-fail capture.**
- Digest: SHA-256 over domain prefix `"VSSNAP1-VSPC-v1\0"` + the 18 (x,y) lineage cells in **ascending (x,y) lexicographic order**, indexed **row-major `grid->items[x + y*width]`** (live DsGrid is row-major; ds_grid_write serialization is column-major — do NOT swap axes), with **exact canonical per-tag byte encoding** (normalize numeric type promotion; bool tagged identically in C and Python). Matching Python helper in `session/lineage.py`/`session/vssnap.py`. **Golden vector tested by BOTH test_capture_pools.c AND tests/test_vssnap.py (cross-language parity, not C-only circular).**

**Interfaces:**
- Produces: per-chunk capture functions (pure graph refs). **DIGS emission is NOT here (moved to Task 4b/5, review #3).** Unsupported-family hard-fail predicates with **correct idle sentinels** (review #5): physics (runner->physics/physicsResources/physicsRooms + live AND savedRoomStates instances' physicsBody), particles (particleSystemPool/particleTypePool nonempty), vertex (vertexFormats/newVertexFormat/vertexBuffers nonempty + vertexFormatBit + **currentVertexFormatId != 1** (idle=1, NOT 0) + vertexBufferCount), async (asyncBufferGroupActive/asyncSaveLoadQueue + asyncBufferGroupName/asyncBufferGroupOps + **xboxAccountPickerPendingId != -1** (idle=-1, NOT 0) + xboxAccountPickerPadIndex), call_later (callLaterEntries nonempty), audio (audioEmitters nonempty + **hasActiveStreams vtable** + **fmodSystem != nullptr** on base AudioSystem), open files (**all three: openTextFiles[0..31].isOpen==false, openBinaryFiles[0..31].isOpen==false, arrlen(fileFindResults)==0 && fileFindPosition==0**), **d3d (VMBuiltins_hasNontrivialD3DState — B5, IN Phase 1, not deferred to Phase 3)**.
- Consumes: Tasks 1-3.

**Steps:**
- [ ] **Step 1: Failing test:** pool tombstone positions exact (5 freed-flag pools + dsMap nullptr semantics); **dsMap iteration order round-trips AFTER ds_map_delete scrambles it (swap-remove), not just insert a,b,c** (review #8); buffer position/usedSize/invariants exact; INI dirty flag + exact array order survives; RNG lane/index exact; layer order exact; **full tileElement/tilemapData round-trip; borrowed-element rebind keys; dead-instanceId liveness**; savedRoomStates round-trip; **VSPC golden vector matches (C side)**; negative: **each unsupported family with correct sentinel → named hard-fail (7-family matrix + fmodSystem + d3d), active file_find/open handles → hard-fail**.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_pools` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_pools && ctest --test-dir engine/build-test -R capture_pools -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (audio_system.h/vm_builtins.c touched).
- [ ] **Step 6: Commit.**

### Task 4b: Top-level capture pipeline — Runner_captureSemantic + META + DIGS

**Files:**
- Create: `engine/src/snapshot/capture_semantic.c` (**`Runner_captureSemantic(Runner*, const CaptureRequest*) -> SemanticSnapshot*`** — master-plan L100; orchestrates 16-predicate quiescence hard-assert → per-chunk capture (INST/DSCR/FILE/TIME/INPT/ROOM/VSPC) → **GRPH intern tables written LAST** → META header (schema version, donor hash, real width, capture frame/lane, feature flags) → **DIGS chunk computed over decoded wire structs + committed** (review #3) → VSSNAP1 writer commit; backend surface/audio callbacks NULL in Phase 1, injected Phases 3/4). **Split file-commit from snapshot-build: `vssnap_write_semantic(path, const SemanticSnapshot*)`, `vssnap_read_semantic(path, const DataWin*) -> SemanticSnapshot*`, `SemanticSnapshot_free` (needed by Phase 2 decode-before-commit — review #11).** **JSON-header↔binary-META cross-field equality enforced (donor_sha256, schema_major/minor, real_width, capture_frame, chunk_list — review #10).**
- Create: `engine/tests/test_capture_semantic.c`.
- Modify: `engine/src/cli/args.c` + `engine/src/loop.c` (**additive `--capture-semantic <path>` CLI flag at the post-full-frame boundary loop.c:3853-3871 for the donor replay end-to-end test — review #11: Task 4b needs a concrete entry point**).
- Modify: `engine/CMakeLists.txt` (layer-2 lib).

**Interfaces:**
- Produces: the single top-level capture entry later phases call; META + GRPH + DIGS chunk emission/validation; SemanticSnapshot detached representation consumed by Phase 2 install; read/free pair.
- Consumes: Tasks 1-4 chunk capturers + wire structs.

**Steps:**
- [ ] **Step 1: Failing test:** capture a donor replay fixture end-to-end via `--capture-semantic` (after `tools/build_engine.sh`) → valid VSSNAP1 with META+GRPH+all P1 chunks+DIGS; reader validates; re-encode byte-equal; **DIGS round-trips**; quiescence violation → named hard-fail before any chunk written; **JSON-header↔META mismatch → hard-fail**.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_semantic` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_semantic && ctest --test-dir engine/build-test -R capture_semantic -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (args.c/loop.c touched).
- [ ] **Step 6: Commit.**

### Task 5: snapdump tool + Python container validator + DIGS emitter + live-Runner comparator

**Files:**
- Create: `engine/tools/snapdump.c` (renders chunks to JSON via the **shared layer-1 parser + JSON formatter**; JSON never authoritative).
- Create: `session/vssnap.py` (header/manifest/chunk-SHA-256 validation + **VSPC cross-language parity helper**, called by SlotStore on commit in Phase 2).
- Create: `tests/test_vssnap.py`.
- Create: `engine/src/snapshot/digs.c` (**in layer-1 butterscotch_vssnap**, operates on decoded wire structs, NOT Runner* — review #3).
- Create: `engine/tests/test_capture_completeness.c` (**live-Runner* independent comparator + per-field tamper harness — review #3, breaks the omission circle**: for every serialized Runner/VMContext/Instance/pool field, mutate it on Runner* one at a time, assert captured chunk bytes AND DIGS change; an omitted/constant-default field fails this).
- Modify: `engine/CMakeLists.txt` (snapdump executable OUTSIDE src glob, **links layer-1 butterscotch_vssnap ONLY**; digs.c in layer-1; comparator test links layer-2 + helper).

**Interfaces:**
- Produces: `snapdump <file.vssnap> [--chunk FOURCC]` → JSON on stdout; `session.vssnap.validate(path) -> VssnapManifest` raising on any §3.2 violation; DIGS emitter; completeness comparator.
- Consumes: Tasks 1-4b.

**Steps:**
- [ ] **Step 1: Failing tests:** snapdump renders a known container (golden JSON); Python validator accepts valid container, rejects each Task 1 negative case with named errors; **VSPC golden vector parity C-vs-Python**; DIGS digests stable across re-encode; **completeness comparator: per-field tamper changes bytes+DIGS (and a deliberately-omitted field is detected)**.
- [ ] **Step 2: Run → FAIL:** `python3 -m pytest tests/test_vssnap.py -q` → import errors; `cmake --build engine/build-test --target snapdump` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `python3 -m pytest tests/test_vssnap.py -q` → green; `cmake --build engine/build-test --target snapdump test_vssnap_container && ./engine/build-test/test_vssnap_container --write-fixture tests/fixtures/p1b/container-sample.vssnap && ./engine/build-test/snapdump tests/fixtures/p1b/container-sample.vssnap` → golden JSON match; **snapdump + validate ALSO run against a full Task 4b donor-captured container (all P1 chunks, ≥1 deflated + ≥1 uncompressed — review #14)**.
- [ ] **Step 5: Full suite + regression gate:** `python3 -m pytest tests/ -q` → all green (114 existing + new); `bash tools/gate_engine_regression.sh` → PASS.
- [ ] **Step 6: Commit** (both repos: engine lib/tool; Annotated session/vssnap.py + tests).

---

## Phase 1 gate (M1)

**Rebuild first:** `bash tools/build_engine.sh && cmake --build engine/build-test -j && cmake --build engine/build-asan -j`. Then:
- `ctest --test-dir engine/build-test -V` all green; `python3 -m pytest tests/ -q` all green.
- snapdump renders any captured chunk set (sample + full donor container).
- round-trip + re-encode + negative decode + negative capture suites (incl. 7-family matrix + fmodSystem + d3d) pass.
- **live-Runner completeness comparator + per-field tamper harness pass (omission circle broken).**
- **VSPC C-vs-Python golden parity pass.**
- `bash tools/gate_engine_regression.sh` PASS; `bash tools/gate_restore.sh` 13/13 (replay lane RUN — Neon #13.2).
- **ASan/leaks (review #11):** `engine/build-asan` CTests (no detect_leaks) + `leaks --atExit` on plain Debug for all negative-decode tests → zero OOB/UAF/leaks.
- Contrarian review per task; whole-phase review at gate.

### Carry-forward cross-reference matrix (review #1 — every item wired)

| Item | Phase 1 task step | Cross-phase copy |
|---|---|---|
| I1 resource hardening | T1 Step 1/3 (cap), T2 Step 1/3 (cell budget + overflow-safe growth) | — |
| I2 depth bound | T2 Step 1/3 (VSSNAP_MAX_GRAPH_DEPTH + negative) | — |
| I3 static-struct fixture | T2 Step 1 (fixture), T3 Step 1 (runner integration) | — |
| I4 CI gating | T0 Step 1-3 (ENABLE_P1B_SPIKES + APPLE/POSIX) | — |
| M1 owned-string contract | T2 Step 3 (header contract/setter) | — |
| M2 quarantine machinery | T0 Step 2 (spike_cli.c, drop duplicate reader) | — |
| M3 artifact quality | T0 (retire/upgrade), T2 (builtin NAME) | — |
| T5 path guard | T0 Step 2 (realpath/stat) | — |
| B1 graph-derived census | T2/T3 (walker API) | Phase 2 Task 1 (teardown calls it) |
| B2 struct-static two-pass | T2 Step 3 (two-pass) | Phase 2 Task 1 |
| B3 legacy-array fixtures | T2 Step 1 (null-owner jagged 2D) | — |
| B4 applicationSurfaceId | — (capture-only) | Phase 2 Task 4 + Phase 3 Task 1 (explicit id + two-phase swap) |
| B5 d3d hard-fail | T4 Step 1/3 (VMBuiltins_hasNontrivialD3DState) + depth-verdict wording | Phase 3 Task 2 (consume) |
