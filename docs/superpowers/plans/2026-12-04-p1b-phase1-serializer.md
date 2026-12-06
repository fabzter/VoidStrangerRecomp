# P1b Phase 1 — Serializer Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.
> **Revision 2 (2026-12-06):** reconciles the agy/Neon pre-execution plan review (14 findings, 4 P0). Full review: `/tmp/p1b-phase1-plan-review.md`. Every Phase-0 carry-forward item is now wired into a concrete task step (see the cross-reference matrix at the M1 gate). Do NOT execute the revision-1 task list.
> **Revision 2.1 (2026-12-06):** surgical patch after the agy confirmation pass (`/tmp/p1b-phase1-plan-confirm.md`, verdict: architecture sound, patch before execute). Fixed: digs.c moved to Task 4b (execution-order); 20 FILE/ROOM/TIME fields moved out of INST to their owning Task-4 capturers + actionRelativeFlag restored + wildcards expanded; GRPH registered in spec §3.2 + master-plan Key Interfaces + decode-first-by-fourcc; R4 builtinName contradiction resolved (aliased-with-name passes) + gml_method.c + borrowed lifetime; D3DState extracted to linkable d3d_state.c + audio Files + VSPC literal tag table + duplicate-key/canonical-order tests; Task 0 gates GL spike helpers + platformdefs.h + M2/M3 pinned + T5 ENOENT + symbolic loop.c anchors; Task 4b platformdefs.h + --capture-semantic-frame; Task 5 S-vs-C/C/S comparator split; B1 walker failing test; activeAlarmMask + required-finite list + encode-time refCount; Phase 3 tiles synced.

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

- Inherited from master plan: quiescent-boundary hard-assert list (**all 16 predicates, review #6**); IEEE-754 memcpy reals; non-finite legal in RVALUE_REAL, rejected only where schema requires finite — **literal required-finite list (review #12): deltaTime, gameSpeedOverride, mathEpsilon, fps, fpsReal, mpGrid origin/cell-width/cell-height geometry, GmlBuffer position/usedSize/size/alignment bounds, camera/view/layer scalar transforms; these reject NaN/±Inf on decode, distinct from general RVALUE_REAL which legally holds them**; INT32+ASSET_TYPE_INSTANCE allowed; refcounts reconstructed never trusted (**encode-time: live obj->refCount must equal serialized strong+registry edge count, else hard-fail; decode-time: weak-only closure reconstructed refCount==0 on non-pinned object → hard-fail**); temp+fsync+rename writes (**unique temp name + failure unlink + parent-dir fsync + non-POSIX guards, review #7**); unknown chunk/version/duplicate/trailing-garbage/bad-ref = hard decode error.
- **activeAlarmMask must match alarm[12] (spec §4.9:367, runner.c:4461) — validate on decode, hard-fail on mismatch (review #12).**
- `tools/gate_engine_regression.sh` green after **every** task touching code linked into butterscotch (review #11: Tasks 2/3/4/4b must run it, not just 1/5).
- NEVER modify existing tests/goldens/corpus/verification assets to pass.
- **Canonical serialization order pinned for EVERY map (review #8):** dsMap key-value pairs in exact stb_ds `[0..shlen-1]` table order (iteration observable via ds_map_find_first/next); `selfVars` sorted ascending varID (documented 0-donor-ref assumption for struct_get_names/instance_get_names — verified 0 hits in tree/gml); `tileLayerMap` sorted ascending depth; `disabledObjects` sorted lexicographically by key; dynamic `varNameMap` filtered `varId >= baseDynamicVarID` (recomputed from dataWin->vari) sorted ascending varId with strict uniqueness/range decode checks; `IniFile` in exact `sections[]`/`keys[]` array order (no sort/re-parse).
- Dynamic varNameMap/nextDynamicVarID serialized (spec §4.10); disabledObjects preserved-or-assert-empty (spec §4.5 amended row).
- VSSNAP1 validity = exact donor data.win hash + compatible semantic schema version (§3.4); data.win SHA-256 cached once at DataWin_parse **gated via `options.computeSha256` set true ONLY for the main data.win (symbolic anchor: the `DataWin_parse(currentDataWinPath, options)` call in loop.c — NOT a hardcoded line number; Task 0's deletion shifts it from ~2626 back to ~1375, review #11)** — ma_audio_system.c:977 + al_audio_system.c:1359 keep default false (audiogroup hashing would add 294MB per load). **Streaming hash (init/update/final) when `wholeFileData == nullptr` under per-chunk load, with fseek rewind (review #7).**
- **Build convention (every task):** C targets live in the Phase-0-configured tree. After adding/editing a target: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`. "Run → FAIL" for a new target means the build fails with "No rule to make target"; "Run → PASS" means `cmake --build engine/build-test --target <target> && ctest --test-dir engine/build-test -R <test_name> -V` → passed. Python tests: `python3 -m pytest tests/<file> -q` from the Annotated repo root. Production engine binary for gates: `bash tools/build_engine.sh` (Release `engine/build`, separate from build-test/build-asan).
- **ASan/leaks coverage (review #11):** at M1, run `engine/build-asan` CTests (no detect_leaks on macOS arm64) + `leaks --atExit` on plain Debug binaries for ALL negative-decode tests (failed-mid-decode cleanup paths in vssnap.c/graph_decode.c).

## Review Focus

1. **Capture-omission circle (review #3):** re-encode byte equality proves only codec invertibility on the already-serialized subset — a dropped Runner field passes capture→decode→DIGS, re-encode==encode, and DIGS parity 100% green. **Break it with a live-Runner* independent comparator (layer-2 test) + per-field tamper harness: mutate every serialized Runner/VMContext/Instance/pool field on Runner* one at a time, assert captured chunk bytes change for ALL serialized fields (S+C/S+C), and DIGS change for oracle-channel (S) fields only (see Task 5 for the exact split).**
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
- **M2** quarantine spike machinery → Task 0 (move to spike_cli.c under ENABLE_P1B_SPIKES; quarantine the spike VSPGRPH1 scanner out of the default build — NOT a drop-in swap with spike_graph_decode, which rejects legacy owners the inventory classifies).
- **M3** inventory artifact consumer-quality → Task 0 (RETIRE as Phase-0 evidence, pinned) + Task 2 (builtin identity by NAME not ordinal).
- **T5** operator guard (input≠output) → Task 0 (realpath/stat st_dev+st_ino, not strcmp).
- **B1** graph-derived array/method census → Task 2/3 (live-runner graph walker API) + Phase 2 Task 1 (teardown calls it).
- **B2** struct-valued static selfVars order → Task 2 (two-pass shell-allocate then populate) + Phase 2 Task 1.
- **B3** legacy-array round-trip fixtures → Task 2 Step 1 (null-owner jagged 2D: empty rows, uneven lengths, cross-row cycle).
- **B4** applicationSurfaceId restore ordering/atomicity → Phase 2 Task 4 + Phase 3 Task 1 (explicit id arg + two-phase table build/swap). NOT Phase 1 (capture-only).
- **B5** depth §4 d3d hard-fail → Task 4 (extract D3DState to linkable d3d_state.c + `D3DState_hasNontrivial` predicate + test scalars/drawDepth/models) + depth-verdict.md bare-depth wording fix.

---

### Task 0: Quarantine & gate Phase 0 spike code (NEW — review #1, I4/M2/M3/T5)

**Files:**
- Create: `engine/src/snapshot/spike_cli.c` (move the ~1,251 lines of flag-gated inventory/donor machinery out of `loop.c` — the `spikeWriteBuiltinOwnerInventory`/`spikeGraphWriteDonorSlice` block and their call sites; use symbolic anchors, the line numbers shift after this deletion).
- Modify: `engine/CMakeLists.txt` (gate ALL spike targets/sources behind `-DENABLE_P1B_SPIKES=OFF` default + `APPLE`/POSIX feature checks; remove `target_sources(butterscotch PRIVATE src/snapshot/spike_graph.c)` from the default build; **also gate `GLCommon_spikeResetSurfaceTable` (gl_common.c) and `GLRenderer_spikeRestoreSurfaceTable` (gl_renderer.c) — they are compiled into butterscotch unconditionally today and would fail `nm butterscotch | grep spike`**; spike donor/lifecycle tests skip with a clear message when fixtures absent or non-POSIX).
- Modify: `engine/src/gl_common/gl_common.c` + `engine/src/gl/gl_renderer.c` + `engine/src/gl/gl_renderer.h` + `engine/src/gl_common/gl_common.h` (wrap the two spike surface-table helpers in `#if ENABLE_P1B_SPIKES` so the default build has zero spike symbols).
- Modify: `engine/src/platformdefs.h` (spike CLI flag fields in CommandLineArgs gated under ENABLE_P1B_SPIKES).
- Modify: `engine/src/loop.c` (remove the duplicate hand-maintained VSPGRPH1 reader; **M2 decision: the spike inventory scanner is NOT replaced by spike_graph_decode — that decoder rejects legacy non-null owner tokens the inventory must classify. Keep the spike scanner inside spike_cli.c under ENABLE_P1B_SPIKES (quarantined, not shared); the PRODUCTION Phase-1 path uses the single layer-1 shared parser. The duplicate-reader defect is resolved by quarantining the spike reader out of the default build, not by forcing a drop-in swap.**).
- Modify: `engine/src/cli/args.c` (spike flags only parsed under ENABLE_P1B_SPIKES; **input≠output guard: `stat(out)==0 && in_st.st_dev==out_st.st_dev && in_st.st_ino==out_st.st_ino` OR `realpath(dirname(out))+basename` — NOT `realpath(out)` which fails ENOENT when the output does not yet exist, and NOT strcmp which misses ./foo vs foo and symlinks** — review T5).
- **M3 decision (pinned): RETIRE `out/p1b-spike/builtin-owner-inventory.json` as Phase-0 evidence** (it stays a local gitignored artifact; no schema upgrade). Task 2 uses builtin NAME identity, not the ordinal stable_id. The arithmetic (`77*2+1*3=157` aliased names / `1336-79=1257` unique funcs) is recorded in the Phase-0 report, not re-emitted.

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
- Modify: `engine/src/loop.c` (set options.computeSha256=true for the main data.win parse only, at the **`DataWin_parse(currentDataWinPath, options)` call — symbolic anchor, line number shifts after Task 0**).
- Modify (Annotated): `tools/gate_restore.sh` (route through `tools/build_engine.sh` — master-plan L20, Neon #13.1; **its own Modify entry, cross-repo — review #7**).

**Interfaces:**
- Produces: `VssnapWriter* vssnap_writer_create(path, const VssnapMeta*)`, `vssnap_writer_add_chunk(w, fourcc, version, bytes, len)`, `vssnap_writer_commit(w)`; `VssnapReader* vssnap_reader_open(path)`, `vssnap_reader_chunk(r, fourcc, &bytes, &len, &version)`; validation error enum with named diagnostics; `sha256_init/update/final` + `sha256(bytes,len,out32)`.
- Consumes: butterscotch_miniz; Phase 0 spike lessons.

**Steps:**
- [ ] **Step 1: Failing test** `test_vssnap_container.c`: write 3-chunk container (≥1 deflated + ≥1 uncompressed), read back, chunk bytes+SHA-256 match; `--write-fixture` exports a deterministic container. Negative cases each MUST return the named error: unknown chunk fourcc, unknown chunk version, duplicate chunk, trailing garbage, truncated deflate stream, bad chunk SHA-256, wrong donor hash, truncated file, **bad magic, truncated/invalid-UTF-8/non-object JSON header, chunk_count==0 / missing required META, unknown flags bits, overlapping/out-of-order/gap/overflowing directory offset+compressed_size, compressed_size!=uncompressed_size when uncompressed, deflate bomb (uncompressed_size > VSSNAP_MAX_CHUNK_UNCOMPRESSED_BYTES cap OR decompressed byte count != uncompressed_size), real_width!=8, incompatible semantic major version** (review #10).
- [ ] **Step 2: Build+run → FAIL** (target missing).
- [ ] **Step 3: Implement** sha256 + container per spec §3.2 (explicit integer widths, little-endian, hashes over UNCOMPRESSED payloads, compression never changes canonical bytes; strict contiguous non-overlapping payload offsets; JSON-header↔binary-META cross-field equality enforced at Task 4b). **Scoping (review #3 confirmation): Task 1 lays down the container + META chunk + the vssnap_wire.h SKELETON and the shared parser framework; Tasks 2–4 incrementally add each chunk's POD wire struct + layer-1 wire codec alongside its own tests — NOT every chunk parser upfront in Task 1.**
- [ ] **Step 4: Run → PASS:** `ctest --test-dir engine/build-test -R vssnap_container -V`; `./engine/build-test/test_vssnap_container --write-fixture tests/fixtures/p1b/container-sample.vssnap` produces a deterministic fixture.
- [ ] **Step 5: Regression + replay gates** (data_win.c/loop.c touched): `bash tools/gate_engine_regression.sh` → PASS AND `bash tools/gate_restore.sh` → 13/13 (replay lane RUN — Neon #13.2).
- [ ] **Step 6: Commit** (BOTH repos): engine `git commit -m "feat(p1b): VSSNAP1 container codec + SHA-256 + strict validation"`; Annotated `git add tools/gate_restore.sh tests/fixtures/p1b/container-sample.vssnap && git commit -m "chore(p1b): route gate_restore through build_engine.sh + container fixture"`.

### Task 2: Object-graph encoder/decoder (production) — snapshot-wide identity

**Files:**
- Create: `engine/src/snapshot/graph_encode.c`, `graph_decode.c`, `graph_internal.h` (layer-2 adapter; wire structs live in layer-1 vssnap_wire.h).
- Create: `engine/tests/test_graph_roundtrip.c`.
- Modify: `engine/src/gml_method.h` + `engine/src/gml_method.c` (`GMLMethod_createBuiltin`) + `engine/src/vm.c` (**add `const char* builtinName` to GMLMethod, populated at creation vm.c:2739** — review #4 option (b), ruling R4). **Borrowed lifetime: decoded `builtinName` borrows `vmContext->builtinMap[slot].key` (immutable for the process); decoded `unresolvedName` binds to `dataWin->func` or a snapshot-transferred arena. `GMLMethod_decRef` does NOT free these borrowed pointers (gml_method.c:58-64) — document this so no double-free/UAF.**
- Modify: `engine/CMakeLists.txt` (layer-2 `butterscotch_snapshot_core` linking layer-1; **test-only link helper for engine-model closure + physics/box2d stubs**; test target links layer-2 + helper).

**Interfaces:**
- Produces: `GraphEncoder`/`GraphDecoder` over real engine types. **Snapshot-wide intern tables (dense strings[]/arrays[]/methods[]/structs[]/instances[]) built BEFORE emitting chunk bytes; emitted as a dedicated GRPH chunk written LAST.** INST roots / DSCR pool entries / ROOM savedRoomStates emit pure `(kind, graph_id)` references — **never inline REF_DEF across chunks** (review #2, ruling R2). RValue full kind set + ownsReference/gmlStackType/assetRefType. Graph ids never addresses.
- **Refcounts reconstructed ONCE globally across INST+DSCR+ROOM** from strong refs + registry/implicit refs: **+1 per structInstances entry, +0 for staticStructs[i] and staticParent, 0 registry ref for globalScopeInstance** (review #2; Phase-0 donor walker double-counted statics — masked by f996 structs=0). Reconstruction failure = decode error.
- **Builtin methods encoded by canonical UTF-8 NAME** (not build-local ordinal), validated against vmContext->builtinMap on decode. **R4 pass-vs-fail (resolves the rev2 contradiction): an aliased builtin WITH a valid `builtinName` encodes/decodes SUCCESSFULLY (the name disambiguates the 78 alias groups). Hard-fail ONLY when: (a) `builtinName == nullptr` AND pointer reverse-lookup lands in an alias group (ambiguous, un-named); (b) `builtinName` is absent from `vmContext->builtinMap`; or (c) `VM_findBuiltin(builtinName) != method->builtin` (name/pointer mismatch). Unknown pointers (not in any registration) hard-fail.** Negative tests for each fail case + a positive aliased-with-name round-trip.
- **Decoded non-owning RVALUE_STRING lifetime rule (ruling R5):** strings pointing into dataWin->strg stored as strg index; non-strg strings promoted to ownsReference=true / arena transfer before SemanticSnapshot free (no UAF).
- **Live-room Instance encoding:** strip the `collisionCells != nullptr` rejection; **drop spatialGridDirty + lastCollisionQueryId from the wire schema** (spec §4.9 verdict D, derived); encode the full ~45 instance fields (coords/flags/motion/path/alarms/timeline/sprite/depth/layer), not a synthetic flattened array (review #4).
- **Resource hardening (I1):** accumulate total legacy-row cells BEFORE allocation, validate against minimum-payload budget + explicit memory cap; overflow-safe growth (fix signed-int32 `newCap *= 2` UB). **Depth bound (I2):** VSSNAP_MAX_GRAPH_DEPTH on encode/decode/ownership-scan (or iterative traversal).
- **Owned-string mutation contract (M1):** header prohibits owned-string overwrite OR requires release-before-mutation; show the correct pattern (or read-only decoded graph + setter helper).
- **Two-pass static selfVars (B2):** shell-allocate all static structs, then populate selfVars (forward static-to-static refs resolve).
- **Live-runner graph walker API (B1):** expose reachable arrays/methods census from the object graph (not constructor-provenance) — consumed by Phase 2 teardown.
- Consumes: Task 1 container + wire structs; Phase 0 inventory hard-fail cases; engine rvalue.h/gml_array.h/gml_method.h/vm.h.

**Steps:**
- [ ] **Step 1: Failing test:** hand-built cyclic/shared graphs on REAL engine types + identity-behavior assertions (mutate through one ref, other sees it) + re-encode byte equality + global refcount reconstruction checks. **NEW fixtures (review #4/#1, I3/B3): non-empty structInstances; pinned staticParent parent/child chains + constructorCodeIndex; struct-valued static selfVars (two-pass); unique + aliased-with-name (PASSES) + un-named-aliased/unknown/mismatched builtin methods (each hard-fails per R4); null-owner jagged 2D GML_LEGACY_ARRAY (empty rows, uneven lengths, cross-row cycle); live-room Instance with non-null collisionCells.** **Cross-chunk sharing here uses SYNTHETIC multi-root GraphEncoder registration (array weakly referenced by root A, strongly owned by root B, also referenced by root C) — the REAL INST+DSCR+ROOM cross-chunk test lives in Task 4b once those capturers exist.** **B1 walker failing test: register a pure array cycle (a[0]=a) reachable from a synthetic root and assert the graph-walker census discovers it (constructor-provenance-only would miss it); the live-Runner* version is exercised in Task 3/4b.** Negative decode: dangling graph id, bad RValue flag combo, **weak-only closure (reconstructed refCount==0 on non-pinned object)**, pointer-shaped legacy owner, **deep-nesting > VSSNAP_MAX_GRAPH_DEPTH, legacy-row alloc bomb > memory cap, bool byte/int32 outside {0,1}, embedded NUL in C-string** (review #12). **Encode-time negative: live obj->refCount disagreeing with serialized strong+registry edge count → encode hard-fail (review #12).**
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_graph_roundtrip` → "No rule to make target".
- [ ] **Step 3: Implement** production encoder/decoder (snapshot-wide intern, GRPH-last, pure refs, global closure, builtin-name identity, string-lifetime rule, resource hardening, two-pass statics, graph walker).
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_graph_roundtrip && ctest --test-dir engine/build-test -R graph_roundtrip -V` → passed.
- [ ] **Step 5: Tamper-check:** break interning (deep-copy shared arrays) → identity-behavior test MUST fail → restore. **Per-field tamper (review #3): mutate a serialized Instance/GMLArray/GMLMethod field, assert chunk bytes change. (Runner*-level tamper belongs to Tasks 3–5 where capture_runner.c exists; Task 2 has no Runner* capturer yet.)**
- [ ] **Step 6: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (gml_method.h/vm.c touched).
- [ ] **Step 7: Commit:** `git commit -m "feat(p1b): identity-preserving object graph encoder/decoder, snapshot-wide intern + global refcount closure"`.

### Task 3: Runner inventory capture — instances/globals/statics/VM state

**Files:**
- Create: `engine/src/snapshot/capture_runner.c` (**INST chunk ONLY** — instance registry order, self-vars, struct instances, globalScopeInstance, static structs + staticInitialized, dynamic varNameMap/nextDynamicVarID, disabledObjects; **currentArrayOwner serialized as 9-byte null|u64 token — ruling R6, NOT asserted null**; **vmContext->actionRelativeFlag (restored — accidentally dropped in rev2)**; PLUS the §4 scalar/loop fields that belong to INST/runner-global state, exact names (no wildcards): paused, appSurfaceEnabled, appSurfaceAutoDraw, usingAppSurface, applicationWidth, applicationHeight, oldApplicationWidth, oldApplicationHeight, score, lives, health, mpPotMaxrot, mpPotStep, mpPotAhead, mpPotOnSpot, dateTimeLocal, mathEpsilon, collisionCompatibilityMode, guiWidth, guiHeight, currentCursor, cursorSprite, cursorSpriteSubimage, windowTitle, drawEnabled, forceDrawDepth, forcedDepth, applyOffsetForPrimitives, surfaceStack (**sentinel -1**), asyncLoadMapId, eventDataMapId, asyncBufferNextRequestId, xboxAsyncIdCounter, nextCallLaterId, osType, debugMode, freeCamPanX, freeCamPanY, freeCamZoom, applicationSurfaceId, audioOutputSuppressed (assert false), observedRandomizeSeeds (assert empty), gameStartFired, frameCount, nextInstanceId, pendingRoom. **NOT here (moved to their owning Task-4 capturers, review #5): currentIniPath/cachedIniPath → FILE (capture_file.c); currentRoomIndex/currentRoomOrderPosition/backgroundColor/drawBackgroundColor/viewsEnabled/tileLayerMap/nextLayerId/nextLayerDrawOrder/defaultCameras/userCameras/surfaceCamera/guiCamera → ROOM (capture_layers.c); deltaTime/gameSpeedOverride/fps/fpsReal/initialRandomSeed/randomizeEntropyEnabled → TIME (capture_time.c).** **lastMusicInstance/requestedMasterGain explicitly deferred to Phase 4 AUDI (documented, not silently skipped).**
- Create: `engine/tests/test_capture_instances.c`.
- Modify: `engine/CMakeLists.txt` (capture_runner.c into layer-2).

**Interfaces:**
- Produces: `capture_instances(Runner*, GraphEncoder*)` emitting INST chunk (pure graph refs); **all 16 master-plan quiescence predicates hard-asserted before capture, spelled out (no double-counting): stack.top == 0, envStack == nullptr, exceptionHandlerStackTop == 0, instanceSnapshots empty, exception == nullptr, parkedException == nullptr, shouldExit == false, inGuiPass == false, savearefBalance == 0, deferInstanceDepthChanges == false, deferredInstanceDepthChanges empty, pendingWorkingDirectory == nullptr, pendingLaunchParameters == nullptr, pendingRoom == -1, eventDispatchInstances empty, currentCallFrame == nullptr.** **currentArrayOwner is NOT a quiescence predicate (serialized instead).** **destroyed-instance inconsistency at boundary = hard-fail (spec §4.9).**
- Consumes: Task 2 graph; runner.h/instance.h/vm.h layouts.

**Steps:**
- [ ] **Step 1: Failing test:** capture a synthetic runner population (or donor replay fixture), decode, assert instance ORDER preserved, static values + staticInitialized bits exact, dynamic var ids round-trip (with baseDynamicVarID split + uniqueness/range checks), disabledObjects preserved, **currentArrayOwner token round-trips (non-null case)**; **each of the 16 quiescence predicates has a negative case → named hard-fail** (review #6); destroyed-instance inconsistency → hard-fail. **Negative decode (confirm2 note 3): activeAlarmMask mismatch vs alarm[12] → hard-fail; required-finite fields (deltaTime/gameSpeedOverride/mathEpsilon/fps/fpsReal) holding NaN/±Inf → hard-fail.**
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_instances` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_instances && ctest --test-dir engine/build-test -R capture_instances -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS.
- [ ] **Step 6: Commit.**

### Task 4: ds/buffer/mp-grid pools + INI + input/RNG/time + layers/tiles + unsupported-family hard-fails

**Files:**
- Create: `engine/src/snapshot/capture_pools.c` (DSCR: **all 6 ds pools named explicitly — dsList/dsQueue/dsStack/dsPriority/dsGrid/dsMap** (review #5); dsList/Queue/Stack/Priority/Grid tombstones via `freed` flag; **dsMapPool has NO freed flag — nullptr = empty-or-destroyed, append-only** (review #5, vm_builtins.c:5022); dsMap exact stb_ds table order; buffers bytes/size/position/usedSize/alignment/type with invariants; mp grids), `capture_file.c` (FILE: currentIni/cachedIni/dirty, exact IniFile array order, **+ currentIniPath/cachedIniPath moved here from INST** — review #5), `capture_time.c` (TIME: logical time base, RNG lanes+index+entropy provenance, **+ deltaTime/gameSpeedOverride/fps/fpsReal/initialRandomSeed/randomizeEntropyEnabled moved here from INST** — review #5), `capture_input.c` (INPT: keyboard/mouse/gamepad persistent state), `capture_layers.c` (ROOM: runtime layer order, **FULL tileElement + tilemapData (flat integer arrays) — ruling R7, avoids P1/P3 schema break**, views/cameras/backgrounds, **savedRoomStates for ALL initialized persistent rooms**; **every RuntimeLayerElementType enumerated (Background=1/Instance=2/Sprite=4/Tilemap=5/Tile=7); borrowed elements encode (roomIndex,layerId,elementIndex) rebind identity; RuntimeSpriteElement.name borrowed-pointer rebind (into parsed RoomLayerAssetsData.sprites, or nullptr if dynamic); dead RuntimeLayerElement.instanceId checked for liveness per runner.h:248, not naive membership hard-fail** — review #13; **+ currentRoomIndex/currentRoomOrderPosition/backgroundColor/drawBackgroundColor/viewsEnabled/tileLayerMap/nextLayerId/nextLayerDrawOrder/defaultCameras/userCameras/surfaceCamera/guiCamera moved here from INST (no duplicate camera serialization)** — review #5), `capture_vspc.c` (**VSPC v1 wire contract pinned — review #9, see below**).
- Modify: `engine/src/audio_system.h` + `engine/src/audio/miniaudio/ma_audio_system.c` + `engine/src/noop_audio_system.c` (**add `bool (*hasActiveStreams)(const AudioSystem*)` to AudioSystemVtable; Noop default false; MaAudioSystem scans streams[].active; guard `audio->vtable->hasActiveStreams != nullptr` for OpenAL/PS2 backends that lack it** — review #5: streams lives in layer-3 MaAudioSystem, unreachable from layer-2 otherwise).
- Create: `engine/src/d3d_state.h` + `engine/src/d3d_state.c` (**extract the small D3DState/D3DModel struct + `bool D3DState_hasNontrivial(const Renderer*, const char** outReason)` predicate out of the 26,697-line vm_builtins.c into a tiny linkable TU** — review #5: exporting from vm_builtins.c makes it unlinkable in standalone layer-2 CTests without the whole engine stack, and stubbing it makes the negative d3d test vacuous. vm_builtins.c includes d3d_state.h. **LINK PLACEMENT (confirm2 note 1): CMakeLists.txt:180 globs src/*.c into butterscotch, so d3d_state.c is ALREADY compiled into butterscotch — put it in the TEST-ONLY LINK HELPER for layer-2 CTests (like gml_array.c/instance.c), NOT in butterscotch_snapshot_core's target_sources, or linking layer-2 into butterscotch duplicates D3DState_hasNontrivial.** Predicate checks mode/hidden/write/cull/perspective != defaults OR renderer->drawDepth != 0.0f OR arrlen(models)>0 OR recording/non-freed model payload — B5).
- Modify: `engine/src/vm_builtins.c` + `engine/src/vm_builtins.h` (use the extracted d3d_state.h; keep VMBuiltins_isD3DActive as a thin wrapper if needed).
- Modify (Annotated, local gitignored): `out/p1b-spike/depth-verdict.md` (**B5 bare-depth wording fix already applied 2026-12-06: obj_graysmemories_Step_0.gml:6 "Graysmemories depth:" singular debug label noted as neither draw-order nor instance depth; checkbox here confirms the doc edit is part of B5, not orphaned**).
- Create: `engine/tests/test_capture_pools.c`.
- Modify: `engine/CMakeLists.txt` (capture_pools/file/time/input/layers/vspc into layer-2).

**VSPC v1 wire contract (review #9, ruling — pinned so C and Python agree):**
- Payload: `uint8_t present` + `uint8_t sha256[32]`. `present=0` → no obj_inventory in live/saved rooms, 32 zero digest bytes. `present=1` → exactly one obj_inventory with live 23×4 ds_player_info resolved via VARI name. **>1 obj_inventory instance, or freed/wrong-size grid → hard-fail capture.**
- Digest: SHA-256 over domain prefix `"VSSNAP1-VSPC-v1\0"` + the 18 (x,y) lineage cells in **ascending (x,y) lexicographic order**, indexed **row-major `grid->items[x + y*width]`** (live DsGrid is row-major; ds_grid_write serialization is column-major — do NOT swap axes). **Literal canonical per-tag byte encoding (pinned so C and Python cannot diverge — review #9):** each cell = `u8 tag` then payload: `UNDEFINED=0` (no payload); `BOOL=1` + `u8 0|1`; `INT32=2` + `i32 LE`; `INT64=3` + `i64 LE`; `REAL=4` + `f64 IEEE-754 LE`; `STRING=5` + `u32 len LE` + `utf8 bytes` (no NUL). **Normalization rule: a live RVALUE_INT32/INT64 cell is promoted to REAL=4 f64 for the digest (so int 0 and real 0.0 hash identically); -0.0 is normalized to +0.0 before encoding; BOOL stays BOOL=1 (NOT promoted to real). The Python helper applies the identical promotion/normalization.** Matching helper in `session/lineage.py`/`session/vssnap.py`. **Golden vector tested by BOTH test_capture_pools.c AND tests/test_vssnap.py (cross-language parity, not C-only circular).**
- **VSPC edge cases (confirm2 note 4): a lineage cell holding a non-scalar (RVALUE_ARRAY/STRUCT/METHOD) → hard-fail capture (the 18 cells are scalar counters/timestamps by donor invariant). Non-finite REAL → canonicalize NaN to a single fixed bit pattern identically in C and Python (or hard-fail); INT64→f64 promotion rounds |v|>2^53, safe for VS counters/timestamps.**

**Interfaces:**
- Produces: per-chunk capture functions (pure graph refs). **DIGS emission is NOT here (moved to Task 4b, review #3).** Unsupported-family hard-fail predicates with **correct idle sentinels** (review #5): physics (runner->physics/physicsResources/physicsRooms + live AND savedRoomStates instances' physicsBody), particles (particleSystemPool/particleTypePool nonempty), vertex (vertexFormats/newVertexFormat/vertexBuffers nonempty + vertexFormatBit + **currentVertexFormatId != 1** (idle=1, NOT 0) + vertexBufferCount), async (asyncBufferGroupActive/asyncSaveLoadQueue + asyncBufferGroupName/asyncBufferGroupOps + **xboxAccountPickerPendingId != -1** (idle=-1, NOT 0) + xboxAccountPickerPadIndex), call_later (callLaterEntries nonempty), audio (audioEmitters nonempty + **hasActiveStreams vtable (guarded != nullptr)** + **fmodSystem != nullptr** on base AudioSystem), open files (**all three: openTextFiles[0..31].isOpen==false, openBinaryFiles[0..31].isOpen==false, arrlen(fileFindResults)==0 && fileFindPosition==0**), **d3d (D3DState_hasNontrivial from the extracted d3d_state.c — B5, IN Phase 1, linkable in layer-2 CTests, not deferred to Phase 3)**.
- Consumes: Tasks 1-3.

**Steps:**
- [ ] **Step 1: Failing test:** pool tombstone positions exact (5 freed-flag pools + dsMap nullptr semantics); **dsMap iteration order round-trips AFTER ds_map_delete scrambles it (swap-remove), not just insert a,b,c** (review #8); **duplicate ds_map key on decode → named hard-fail** (review #8); **tileLayerMap canonical-order round-trip (sorted ascending depth) + disabledObjects canonical-order round-trip (sorted lexicographically by key)** (review #8); buffer position/usedSize/invariants exact; INI dirty flag + exact array order survives; RNG lane/index exact; layer order exact; **full tileElement/tilemapData round-trip; borrowed-element rebind keys; RuntimeSpriteElement.name rebind; dead-instanceId liveness**; savedRoomStates round-trip; **VSPC golden vector matches (C side, literal tag table)**; negative: **each unsupported family with correct sentinel → named hard-fail (7-family matrix + fmodSystem + d3d via D3DState_hasNontrivial), active file_find/open handles → hard-fail**.
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_pools` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_pools && ctest --test-dir engine/build-test -R capture_pools -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (audio_system.h/vm_builtins.c touched).
- [ ] **Step 6: Commit.**

### Task 4b: Top-level capture pipeline — Runner_captureSemantic + META + DIGS

**Files:**
- Create: `engine/src/snapshot/capture_semantic.c` (**`Runner_captureSemantic(Runner*, const CaptureRequest*) -> SemanticSnapshot*`** — master-plan L100; orchestrates 16-predicate quiescence hard-assert → per-chunk capture (INST/DSCR/FILE/TIME/INPT/ROOM/VSPC) → **GRPH intern tables written LAST** → META header (schema version, donor hash, real width, capture frame/lane, feature flags) → **DIGS chunk computed over decoded wire structs + committed** (review #3) → VSSNAP1 writer commit; backend surface/audio callbacks NULL in Phase 1, injected Phases 3/4). **Split file-commit from snapshot-build: `vssnap_write_semantic(path, const SemanticSnapshot*)`, `vssnap_read_semantic(path, const DataWin*) -> SemanticSnapshot*`, `SemanticSnapshot_free` (needed by Phase 2 decode-before-commit — review #11).** **JSON-header↔binary-META cross-field equality enforced (donor_sha256, schema_major/minor, real_width, capture_frame, chunk_list — review #10).**
- Create: `engine/src/snapshot/digs.c` (**in layer-1 butterscotch_vssnap; operates on decoded wire structs, NOT Runner*. CREATED HERE in Task 4b — NOT Task 5 — because capture_semantic.c computes/commits/tests DIGS in this task; moving it to Task 5 was a sequential-execution break, review #3 confirmation.** Task 5 consumes it for the completeness comparator + snapdump).
- Create: `engine/tests/test_capture_semantic.c`.
- Modify: `engine/src/platformdefs.h` (CommandLineArgs: add `--capture-semantic <path>` + **`--capture-semantic-frame <N>`** fields — review #11: without a target frame the flag fires every frame or has no target on a 996-frame replay).
- Modify: `engine/src/cli/args.c` + `engine/src/loop.c` (**additive `--capture-semantic <path>` + `--capture-semantic-frame <N>` at the post-full-frame boundary — use the SYMBOLIC anchor "the post-full-frame save-state boundary above saveStateHandlePendingOperation", NOT a hardcoded line number: Task 0 deletes ~1,251 lines so the pre-Task-0 offset 3853-3871 shifts to ~2602-2620; likewise the main DataWin_parse call is "DataWin_parse(currentDataWinPath, options)" not loop.c:2626 which shifts to ~1375** — review #11).
- Modify: `engine/CMakeLists.txt` (layer-2 lib; digs.c into layer-1).

**Interfaces:**
- Produces: the single top-level capture entry later phases call; META + GRPH + DIGS chunk emission/validation; SemanticSnapshot detached representation consumed by Phase 2 install; read/free pair.
- Consumes: Tasks 1-4 chunk capturers + wire structs.

**Steps:**
- [ ] **Step 1: Failing test:** capture a donor replay fixture end-to-end via `--capture-semantic <path> --capture-semantic-frame 996` (after `tools/build_engine.sh`) → valid VSSNAP1 with META+GRPH+all P1 chunks+DIGS; reader validates; re-encode byte-equal; **DIGS round-trips**; quiescence violation → named hard-fail before any chunk written; **JSON-header↔META mismatch → hard-fail**. **REAL cross-chunk sharing test (review #2, moved here from Task 2 where the capturers didn't exist yet): an array weakly referenced in INST, strongly owned in a DSCR ds_list, AND referenced in ROOM savedRoomStates[r] resolves to ONE graph_id via GRPH; global refcount closure credits the ds_list strong ref exactly once; decode reads GRPH first by fourcc regardless of directory position.** **B1 live-Runner* walker assertion (confirm2 note 3): a pure array cycle (a[0]=a) reachable from a live Runner* instance self-var is discovered by the graph-walker census (the synthetic version is in Task 2; this is the real-Runner proof).**
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_capture_semantic` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_capture_semantic && ctest --test-dir engine/build-test -R capture_semantic -V` → passed.
- [ ] **Step 5: Regression gate:** `bash tools/gate_engine_regression.sh` → PASS (args.c/loop.c touched).
- [ ] **Step 6: Commit.**

### Task 5: snapdump tool + Python container validator + live-Runner completeness comparator

**Files:**
- Create: `engine/tools/snapdump.c` (renders chunks to JSON via the **shared layer-1 parser + JSON formatter**; JSON never authoritative).
- Create: `session/vssnap.py` (header/manifest/chunk-SHA-256 validation + **VSPC cross-language parity helper**, called by SlotStore on commit in Phase 2).
- Create: `tests/test_vssnap.py`.
- (digs.c is created in Task 4b, NOT here — it already exists in layer-1; Task 5 consumes it. Review #3 confirmation fixed the execution-order break.)
- Create: `engine/tests/test_capture_completeness.c` (**live-Runner* independent comparator + per-field tamper harness — review #3, breaks the omission circle. S vs C/C/S split (review #3 confirmation): for EVERY serialized field (S + C/S + C) assert the decoded-wire comparator + captured chunk-byte delta changes when the field is mutated on Runner*; assert DIGS delta ONLY for oracle-channel (S) fields — freeCamPanX/Y/Zoom (spec §4.4:258) and debugMode (spec §4.5:273) are serialized C/C/S but EXCLUDED from the vanilla-sim oracle digest, so mutating them must change chunk bytes but NOT DIGS.** An omitted/constant-default field fails the chunk-byte delta).
- Modify: `engine/CMakeLists.txt` (snapdump executable OUTSIDE src glob, **links layer-1 butterscotch_vssnap ONLY**; comparator test links layer-2 + helper).

**Interfaces:**
- Produces: `snapdump <file.vssnap> [--chunk FOURCC]` → JSON on stdout; `session.vssnap.validate(path) -> VssnapManifest` raising on any §3.2 violation; completeness comparator. (DIGS emitter lives in Task 4b's digs.c; Task 5 consumes it.)
- Consumes: Tasks 1-4b.

**Steps:**
- [ ] **Step 1: Failing tests:** snapdump renders a known container (golden JSON); Python validator accepts valid container, rejects each Task 1 negative case with named errors; **VSPC golden vector parity C-vs-Python**; DIGS digests stable across re-encode; **completeness comparator: per-field tamper changes chunk bytes for ALL serialized fields and DIGS for oracle (S) fields only (a deliberately-omitted field is detected by the chunk-byte delta)**.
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
| M2 quarantine machinery | T0 Step 2 (spike_cli.c, quarantine spike scanner) | — |
| M3 artifact quality | T0 (RETIRE, pinned), T2 (builtin NAME) | — |
| T5 path guard | T0 Step 2 (realpath/stat) | — |
| B1 graph-derived census | T2/T3 (walker API) | Phase 2 Task 1 (teardown calls it) |
| B2 struct-static two-pass | T2 Step 3 (two-pass) | Phase 2 Task 1 |
| B3 legacy-array fixtures | T2 Step 1 (null-owner jagged 2D) | — |
| B4 applicationSurfaceId | — (capture-only) | Phase 2 Task 4 + Phase 3 Task 1 (explicit id + two-phase swap) |
| B5 d3d hard-fail | T4 Step 1/3 (D3DState_hasNontrivial from d3d_state.c) + depth-verdict wording | Phase 3 Task 2 (consume) |
