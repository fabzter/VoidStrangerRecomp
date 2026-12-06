# P1b Phase 0 — Spike Gates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task, with a contrarian review after EVERY task (owner mandate 2026-12-04). Steps use checkbox (`- [ ]`) syntax.

**Goal:** De-risk the P1b architecture before any serializer/restore investment: prove the identity-preserving RValue graph round-trips exactly (hand-built cycles + real donor mid-battle state), prove teardown/install is leak-free over 10k iterations under ASan, prove surface pixel capture/upload exactness, and enumerate builtin/owner-token edge cases. M0 is a HARD STOP gate: any failure → package evidence → agy+neon architectural analysis → owner decides (never extend-and-continue).

**Architecture:** C spike harnesses under `engine/src/snapshot/` + `engine/tests/`, built as CTest targets in the existing `if(PLATFORM STREQUAL "cli")` host-test block. Tasks 1 and 3 link and exercise the REAL engine types (`RValue`/`GMLArray`/`GMLMethod`/`Instance`/`DsGrid`/`GmlBuffer`, real `VMContext` static-table/exception teardown) — a toy synthetic population would make M0 vacuous (Neon subplan review #3). The graph spike does not touch Runner lifecycle; the lifecycle spike implements spec §5 teardown order on real types. Production engine behavior changes in Phase 0 are limited to additive spike flags (Tasks 2, 4, 5).

**Tech Stack:** C99, CMake/CTest, ASan (Debug builds only — Release defaults ASan OFF, verified CMakeLists.txt:695-698), existing engine headers (`rvalue.h`, `gml_array.h`, `gml_method.h`, `vm.h`).

**Spec:** `docs/superpowers/specs/2026-12-02-voidstranger-annotated-p1b-design.md` §12 ranks 1-3+9, §13 Phase 0, §3.3, §5, §6.1. Master plan: `docs/superpowers/plans/2026-12-04-p1b-master-plan.md` (rev3, hash #ADBE). Both in VoidStrangerRecomp.

**Repos:** code work in `/Users/fabzter/src/VoidStrangerAnnotated`, engine submodule on branch `vs-p1b` (from vs-harness@7038d8c, contains gate baseline 072d63a — verified). Session repo on branch `p1b`. Donor artifacts local-only, never committed.

## Global Constraints

- Unannotated gameplay stays byte-identical to baseline: `tools/gate_engine_regression.sh` must pass after every task touching production code paths (Tasks 2, 4, 5 add additive flags/helpers; all must be no-ops when their flags are absent).
- NEVER modify existing tests, goldens, corpus recordings, or verification assets to make a spike pass. New harnesses only.
- Real encoding: IEEE-754 bit patterns via memcpy (Release uses -ffast-math -fno-finite-math-only, verified CMakeLists.txt:68). Non-finite reals are LEGAL in RVALUE_REAL (infinity/NaN); reject non-finite only where the schema requires finite.
- RValue combo validator must ALLOW RVALUE_INT32 + assetRefType==ASSET_TYPE_INSTANCE (verified rvalue.h:99,120).
- Reference counts reconstructed from strong refs, never trusted payload data (spec §3.3).
- Surface upload via GLCommon_surfaceSetPixels ONLY (Y-flip correct; surfaceUploadPixels skips flip/flush/bindings — verified gl_common.c:417-454).
- **Three build directories (standard across ALL phases, Neon #16):** `engine/build` = Release via `tools/build_engine.sh` (bash gates, pytest real-engine tests, D3 latency); `engine/build-test` = Debug `-DENABLE_ASAN=OFF` (CTest, snapdump, macOS `leaks --atExit`); `engine/build-asan` = Debug `-DENABLE_ASAN=ON` (ASan CTest targets only).
- **ASan on macOS arm64 (Neon #1, LIVE-VERIFIED this host):** `ASAN_OPTIONS=detect_leaks=1` aborts rc=134 before main ("detect_leaks is not supported on this platform") — NEVER use it. ASan catches UAF/double-free/OOB only. Leak detection = in-process live-allocation/refcount-delta==0 assertions PLUS macOS native `leaks --atExit -- <plain Debug binary>` (rc=1 on leak, rc=0 clean; must run WITHOUT ASan — ASan's allocator hides blocks from `leaks`). CMakeLists.txt:700-703 attaches ASan to `butterscotch PRIVATE` only — Task 3 adds a shared `butterscotch_asan_opts` INTERFACE target linked by butterscotch AND every ASan CTest target, else host tests compile with zero instrumentation and false-pass.
- Timeboxes (spec §12): rank1 3d, rank2 3d, rank3 2d, rank9 0.5d. Exceeding a timebox without a passing gate = M0 failure path, not silent extension.

## Review Focus

1. **Identity split hidden by digest equality** — two refs to one array becoming two copies can produce identical digests yet diverge on later mutation. Task 1 asserts post-decode MUTATION behavior, not just bytes.
2. **Pure array cycle leak** — `a[0]=a` has no registry; decRef-only teardown leaks it every iteration (spec §5 gap, r1 #8.2). Task 3 includes it in the 10k population and tamper-proves the gate catches its absence.
3. **Y-flipped surface upload** — Task 4 uses a vertically asymmetric pattern so an upside-down upload fails byte comparison (a symmetric pattern would pass both ways).
4. **Vacuous leak gate** — a harness that never allocates the cyclic population passes trivially. Task 3 asserts live-allocation delta AND refcount delta == 0 with a populated heap, and the tamper check proves removing the cycle walk goes red.
5. **Donor-slice triviality** — round-tripping frame 1 proves nothing. Task 2 pins mid-battle f996 (ds_player_info, arrays, structs, methods, surfaces all live — corpus proof_cells verified).

---

### Task 1: Graph vertical slice — hand-built cyclic/shared round-trip

**Files:**
- Create: `engine/src/snapshot/spike_graph.h`, `engine/src/snapshot/spike_graph.c`
- Create: `engine/tests/test_spike_graph.c`
- Modify: `engine/CMakeLists.txt` (append target inside the `if(PLATFORM STREQUAL "cli")` host-test block, after `add_test(NAME restore_file_state ...)` ~line 1078)

**Interfaces:**
- Produces: `spike_graph_encode(const RValue* root, GraphInternTables*, size_t* out_len)` / `spike_graph_decode(const uint8_t* bytes, size_t len) -> RValue*` / `spike_graph_free` / `spike_graph_digest`. Operates on REAL engine `RValue`/`GMLArray`/`GMLMethod` types (linked, not copied). Covers ALL 10 RValue kinds incl. RVALUE_ASSETREF; graph-id references, owner tokens (null vs u64), reconstructed refcounts.
- Consumes: engine `rvalue.h` (HEADER-ONLY — no rvalue.c exists, verified) / `gml_array.h` / `gml_method.h` + the real implementations: gml_array.c, gml_method.c, instance.c, int_rvalue_hashmap.c, physics sources (instance.c:90 calls PhysicsEngine_destroyBody), stb_ds.c, log.c.

- [ ] **Step 1: Write the failing test** `engine/tests/test_spike_graph.c`:
  - Fixture A (pure cycle): array `a` with `a[0] = a`.
  - Fixture B (sharing): one array referenced by two structs; mutate through ref 1 after decode, assert ref 2 sees it (identity, not copy).
  - Fixture C (methods): shared script method (codeIndex+boundInstanceId) referenced twice stays one method; unresolved method (name+boundInstanceId) round-trips.
  - Fixture D (reals): +0.0/-0.0/infinity/NaN/1e308 bit-pattern equality via memcmp of the double bits.
  - Fixture E (assetref): RVALUE_ASSETREF round-trip AND RVALUE_INT32 + assetRefType==ASSET_TYPE_INSTANCE round-trip (legal combo, rvalue.h:99,120 — validator must ALLOW it).
  - Assertions: `spike_graph_digest(decode(encode(v))) == spike_graph_digest(v)`; `encode(decode(encode(v))) == encode(v)` byte equality; refcount reconstruction > 0 for every live object; mutation-behavior check for Fixture B.
- [ ] **Step 2: Build + run, verify FAIL** (targets don't exist yet):
  `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target test_spike_graph` → expected: build error "No rule to make target 'test_spike_graph'". (**-DENABLE_ASAN=OFF is MANDATORY: Debug defaults ASan ON (CMakeLists.txt:694-696), and `leaks --atExit` on an ASan-linked binary exits rc=255 even with 0 leaks — live-probed, Neon confirm N1.**)
- [ ] **Step 3: Implement** `spike_graph.h/.c`: intern tables (arrays/methods/structs/strings get ids BEFORE contents), cycle-safe encode (id emitted on revisit), decode builds detached graph then reconstructs refcounts from strong refs, memcpy real bits. Add CMake target linking `tests/test_spike_graph.c src/snapshot/spike_graph.c src/gml_array.c src/gml_method.c src/instance.c src/int_rvalue_hashmap.c ${PHYSICS_SOURCES} src/log.c src/stb_ds.c` + `m`, include dirs `src` + `vendor/stb/ds`, `add_test(NAME spike_graph COMMAND test_spike_graph)`.
- [ ] **Step 4: Run, verify PASS:** `ctest --test-dir engine/build-test -R spike_graph -V` → "1 test passed", all fixtures green.
- [ ] **Step 5: Tamper-check the identity assertion:** temporarily make decode deep-copy shared arrays (break interning) → Fixture B mutation check MUST fail → restore. Record result.
- [ ] **Step 6: Commit** (engine repo, vs-p1b): `git add src/snapshot/spike_graph.* tests/test_spike_graph.c CMakeLists.txt && git commit -m "spike(p1b): identity-preserving graph round-trip vertical slice"`

### Task 2: Real donor slice — mid-battle f996

**Files:**
- Modify: `engine/src/platformdefs.h` (CommandLineArgs lives here, NOT args.h — verified :192) + `engine/src/cli/args.c` (add `--spike-graph-dump <path>` AND `--spike-graph-dump-frame <N>`, defaults nullptr/-1)
- Modify: `engine/src/loop.c` (at the post-full-frame save-state boundary ~L2593: if flag set and frameCount matches, walk globalScopeInstance + runner->instances self-vars + runner->structInstances + vmContext->staticStructs + runner->dsGridPool (ds_player_info), encode via spike_graph, write file, continue normally)
- Create: `engine/tests/test_spike_donor_slice.c`
- Modify: `engine/CMakeLists.txt` (target links spike_graph + input_recording deps for replay)

**Interfaces:**
- Consumes: Task 1 spike_graph encode/decode/digest; existing `--playback-inputs`/`--time-log` replay (P1a, unchanged).
- Produces: `out/p1b-spike/donor-slice-f996.bin` + round-trip parity evidence for M0.

- [ ] **Step 1: Write the failing test** `test_spike_donor_slice.c`: spawn `engine/build/butterscotch` (Release, built by tools/build_engine.sh) with cwd=`original/`, args: `data.win --playback-inputs <abs>/tests/corpus/mid-battle-inputs.v2.json --time-log <abs>/tests/corpus/mid-battle-time.v2.json --headless --seed 1337 --test-legacy-debug-keys --exit-at-frame 996 --spike-graph-dump <abs>/out/p1b-spike/donor-slice-f996.bin --spike-graph-dump-frame 996 --save-folder <tmp>`. (**Neon #2:** --seed 1337 + --test-legacy-debug-keys required: corpus uses PageUp/PageDown debug room navigation to reach room 313; --exit-at-frame 996 required: headless loops forever after playback without it — verified loop.c:2523. All three per oracle_corpus.py:401-402 + corpus.json.) Assert dump exists, decode, re-encode byte equality + digest parity + refcount validity + NON-ZERO counts of arrays/structs/methods/grids in the decoded dump (a hollow walk cannot pass).
- [ ] **Step 2: Build + run, verify FAIL:** `bash tools/build_engine.sh && cmake --build engine/build-test --target test_spike_donor_slice && ctest --test-dir engine/build-test -R spike_donor_slice -V` → engine exits with unknown-flag arg error; test fails on missing dump.
- [ ] **Step 3: Implement** the flag + boundary dump (additive only; no change to existing control flow when flag absent).
- [ ] **Step 4: Build + run, verify PASS:** `bash tools/build_engine.sh && cmake --build engine/build-test --target test_spike_donor_slice && ctest --test-dir engine/build-test -R spike_donor_slice -V` → passed.
- [ ] **Step 5: Regression gate (production code touched):** `bash tools/gate_engine_regression.sh` → "VERDICT: PASS", 7/7 pixel-identical. NEVER edit the gate or its assets.
- [ ] **Step 6: Commit:** `git add src/platformdefs.h src/cli/args.* src/loop.c tests/test_spike_donor_slice.c CMakeLists.txt && git commit -m "spike(p1b): donor mid-battle f996 graph slice dump + round-trip"` (platformdefs.h included — CommandLineArgs lives there, Neon confirm N6a)

### Task 3: 10k teardown/install ASan harness

**Files:**
- Create: `engine/src/snapshot/spike_lifecycle.h`, `engine/src/snapshot/spike_lifecycle.c`
- Create: `engine/tests/test_spike_lifecycle_10k.c`
- Modify: `engine/CMakeLists.txt` (add `butterscotch_asan_opts` INTERFACE target gated on ENABLE_ASAN with -fsanitize=address -fno-omit-frame-pointer compile+link opts; link it into butterscotch AND test_spike_lifecycle_10k — ASan is currently butterscotch PRIVATE only, verified :700-703, so host tests would otherwise get ZERO instrumentation)

**Interfaces:**
- Consumes: Task 1 graph (real types); spec §5 teardown ORDER (physics → VM refs → instances → saved rooms → particles/emitters → ds pools → call-later → structs → maps/layers → mp grids → async → INI → files/file-find → spatial grid) PLUS gap fixes: free the REAL gmlBufferPool, transfer REAL static tables without VM_reset, null exception/parkedException pointers after free.
- Produces: `spike_lifecycle_install/teardown` over a population of REAL `Instance`/`GMLArray`/`GMLMethod`/`RValue`/`DsGrid`/`GmlBuffer`/stb_ds containers + real VMContext static/exception fields (NOT a toy struct — Neon #3) + allocation/refcount counters.

- [ ] **Step 1: Write the failing test** `test_spike_lifecycle_10k.c`: build a population INCLUDING pure array cycles (`a[0]=a`), struct cycles via registry, shared methods, ds-grid/buffer/mp-grid entries, static structs; loop 10000× {install → teardown}; assert live-allocation delta == 0 AND refcount delta == 0 at every 1000th iteration and at end; assert no double-free (exception pointers nulled).
- [ ] **Step 2: Build ASan tree + run, verify FAIL:** `cmake -S engine -B engine/build-asan -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=ON && cmake --build engine/build-asan --target test_spike_lifecycle_10k` → target missing.
- [ ] **Step 3: Implement** spike_lifecycle with the full ordered teardown incl. array-cycle element walk (clear elements before decRef so cycles collect).
- [ ] **Step 4: Run, verify PASS:** `./engine/build-asan/test_spike_lifecycle_10k` → exit 0, "10000 iterations, alloc-delta 0, refcount-delta 0", zero ASan reports (NO detect_leaks — unsupported on macOS arm64, rc=134). THEN leak check on the plain Debug build: `cmake --build engine/build-test --target test_spike_lifecycle_10k && leaks --atExit -- ./engine/build-test/test_spike_lifecycle_10k` → "0 leaks for 0 total leaked bytes", rc=0.
- [ ] **Step 5: Tamper-proof the gate:** comment out the array-cycle element walk → `leaks --atExit` run MUST report leaked cyclic-array blocks (rc=1) AND the in-process alloc-delta assertion MUST fail → restore → green again. Record both outputs. (ASan alone cannot detect leaks on this platform — the tamper proof uses leaks + counters.)
- [ ] **Step 6: Commit:** `git commit -m "spike(p1b): 10k teardown/install ASan harness with cycle-safe teardown"`

### Task 4: Surface pixel capture/upload proof

**Files:**
- Modify: `engine/src/gl_common/gl_common.c` + `engine/src/gl/gl_renderer.c` (additive spike-only surface-table reset/restore helper keeping modernGl->surfaceDepth in sync — surface slots are strictly append-only, verified gl_common.c:324/gl_renderer.c:2593; recreating at an original id needs this helper)
- Create: `engine/tests/test_spike_surface_pixels.c`
- Modify: `engine/CMakeLists.txt` (target links SDL2+OpenGL+renderer sources — GLCommon_surfaceSetPixels calls renderer->vtable->flush, so minimal-source linking is impossible here; alternatively run as `--spike-surface-proof` mode on butterscotch)

**Interfaces:**
- Consumes: `GLCommon_surfaceGetPixels` / `GLCommon_surfaceSetPixels` (verified gl_common.c:417-454), surface create/free/id semantics.
- Produces: pixel-exactness + tombstone/id-preservation evidence for M0; pins SetPixels-only for Phase 3.

- [ ] **Step 1: Write the failing test:** create surface 64×48, draw a VERTICALLY ASYMMETRIC pattern (top row red, bottom row blue, middle gradient — an upside-down upload must fail), getPixels → save; free surface (tombstone); create another surface (id must advance, tombstone preserved); recreate at the ORIGINAL id path per spec §6.1; SetPixels(saved); getPixels → memcmp byte-identical; assert slot count/tombstone positions/applicationSurfaceId semantics.
- [ ] **Step 2: Build + run, verify FAIL:** `cmake --build engine/build-test --target test_spike_surface_pixels` → "No rule to make target" (tree configured in Task 1).
- [ ] **Step 3: Implement** the harness using the real GL surface table (hidden window, no presentation).
- [ ] **Step 4: Build + run, verify PASS:** `cmake --build engine/build-test --target test_spike_surface_pixels && ctest --test-dir engine/build-test -R spike_surface_pixels -V` → passed.
- [ ] **Step 5: Tamper-check Y-flip:** swap SetPixels→UploadPixels in the harness → byte comparison MUST fail (asymmetric pattern) → restore → green. Record.
- [ ] **Step 5b: Regression gate (gl_common.c/gl_renderer.c touched):** `bash tools/gate_engine_regression.sh` → "VERDICT: PASS" (Global Constraint L17; helper must be a no-op when spike flag absent). NEVER edit the gate or its assets.
- [ ] **Step 6: Commit:** `git commit -m "spike(p1b): surface pixel round-trip proof, SetPixels Y-flip pinned"`

### Task 5: Builtin reverse-identity + owner-token inventory (risk #9)

**Files:**
- Modify: `engine/src/platformdefs.h` + `engine/src/cli/args.c` + `engine/src/loop.c` (additive `--spike-builtin-inventory <out.json>` OUTPUT flag AND `--spike-graph-input <path>` INPUT flag on butterscotch — distinct from Task 2's `--spike-graph-dump` WRITER, which would otherwise overwrite donor-slice-f996.bin with frame 1, Neon confirm N2.1; a standalone spike_inventory.c cannot link vm_builtins.c without pulling the entire 26k-line engine stack, Neon #9.2)
- Output: `out/p1b-spike/builtin-owner-inventory.json`

**Interfaces:**
- Consumes: VM builtin registry (`vm_builtins.c` registration table), Task 2 donor dump (owner tokens in real arrays).
- Produces: enumerated builtin stable-identity map + owner-token census; every ambiguous builtin / pointer-shaped legacy owner named as an explicit hard-fail case for Phase 1's schema.

- [ ] **Step 1: Write the failing check** (shell assertion in the task, not a C test): `test -f out/p1b-spike/builtin-owner-inventory.json` fails; inventory must list every registered builtin with a stable reverse identity or a named hard-fail reason, and every distinct owner-token shape in the donor dump (null / u64 / other).
- [ ] **Step 2: Run, verify FAIL:** `bash tools/build_engine.sh && (cd original && ../engine/build/butterscotch data.win --headless --spike-builtin-inventory ../out/p1b-spike/builtin-owner-inventory.json --exit-at-frame 1)` → unknown-flag arg error. (All paths relative to cwd=original/ resolved via ../ — Neon confirm N2.2.)
- [ ] **Step 3: Implement** the flags: walk the VM builtin registry inside the running engine, emit name→stable-id map; read the Task 2 donor dump via --spike-graph-input, scan its arrays for owner tokens; classify.
- [ ] **Step 4: Run, verify PASS:** `bash tools/build_engine.sh && (cd original && ../engine/build/butterscotch data.win --headless --spike-builtin-inventory ../out/p1b-spike/builtin-owner-inventory.json --spike-graph-input ../out/p1b-spike/donor-slice-f996.bin --exit-at-frame 1)` → exit 0; `python3 -c "import json; d=json.load(open('out/p1b-spike/builtin-owner-inventory.json')); assert d['builtins'] and d['owner_tokens']"` → zero unclassified entries; donor-slice-f996.bin UNCHANGED (sha256 before/after).
- [ ] **Step 4b: Regression gate (platformdefs.h/args.c/loop.c touched):** `bash tools/gate_engine_regression.sh` → "VERDICT: PASS" (Global Constraint L17).
- [ ] **Step 5: Commit:** `git add src/platformdefs.h src/cli/args.* src/loop.c && git commit -m "spike(p1b): builtin reverse-identity + owner-token inventory"`

### Task 6: Depth-buffer verdict (rank 3 remainder)

**Files:**
- Create: `out/p1b-spike/depth-verdict.md` (evidence doc, local-only)
- No engine code changes.

**Interfaces:**
- Consumes: donor shader sources (`tree/` decompiled evidence), GML `gpu_set_z*`/`d3d_*` call sites, Task 4 surface harness for pixel comparison.
- Produces: written verdict — color-only restore stands (no stale-depth observation) OR depth is observable → M0 STOP path with evidence.

- [ ] **Step 1: Scan:** `grep -rn "gpu_set_z\|d3d_" /Users/fabzter/src/VoidStrangerRecomp/tree/gml/ | wc -l` and enumerate the 7 donor shaders in `/Users/fabzter/src/VoidStrangerRecomp/tree/shaders/` (tree/ lives in VoidStrangerRecomp, NOT Annotated — Neon #9.3); record every depth-related call site.
- [ ] **Step 2: Pixel-compare** shader-heavy donor rooms across a color-only surface restore (extend Task 4 harness with a shader-room fixture if any depth call site exists; if zero call sites, document the scan as the verdict basis).
- [ ] **Step 3: Write verdict** with the scan output + comparison result. Expected if no 3D evidence: "color-only restore stands; depth cleared/rebuilt by draw passes; residual documented".
- [ ] **Step 4: Verify:** verdict file exists, cites concrete scan counts and fixture results (no hand-waving).
- [ ] **Step 5: Commit** the harness extension if any (verdict doc stays local, out/ is gitignored).

---

## M0 gate (after all six tasks)

Rebuild everything first: `bash tools/build_engine.sh && cmake --build engine/build-test -j && cmake --build engine/build-asan -j`. Then run all: `ctest --test-dir engine/build-test -V` (spike_graph, spike_donor_slice, spike_surface_pixels) + `./engine/build-asan/test_spike_lifecycle_10k` (ASan UAF/double-free/OOB; NO detect_leaks on macOS arm64) + `leaks --atExit -- ./engine/build-test/test_spike_lifecycle_10k` (0 leaks, rc=0) + inventory JSON check + depth verdict + `bash tools/gate_engine_regression.sh`.

- ALL green → M0 passed; proceed to Phase 1 subplan.
- ANY failure or timebox exceeded → **HARD STOP** (owner-resolved): package the failing output + fixture + ASan report into `out/p1b-spike/m0-failure/`, dispatch agy+neon architectural analysis (own pane, humanized prose per skill §8), present solution options to owner. No extend-and-continue, no silent redesign, no test/golden edits to force green.

## Contrarian review contract (every task)

After each task's gate passes, a FRESH contrarian reviewer (different agent/model than the implementer) reads the diff + this subplan + spec §3.3/§5/§6.1 and hunts: identity splits hidden by digests, vacuous assertions, tamper-checks that can't fail, spec drift, production-behavior changes beyond the additive flag. Findings → fix wave → re-gate. Reviewer verifies claims against code, never rubber-stamps.
