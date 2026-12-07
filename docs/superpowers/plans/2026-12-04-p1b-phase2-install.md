# P1b Phase 2 — In-Process Semantic Install Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, contrarian review after EVERY task (owner mandate). Steps use checkbox (`- [ ]`) syntax.

**Goal:** First no-relaunch restore: ordered teardown/install with cache rebuilds, control-plane v2 (named slots, select/load/snapshot, autosave trigger wired-but-gated), the 6-step restore handshake, loop-local/recorder reconciliation, logical-time rebase, surface slot-table structure, held-input neutralization, paused-boundary loop plumbing, cold-start semantic boot, and the D8 failure handoff. Gate: boot/title + movement + file-mutating + held-key-release entries state-dump/DIGS/sandbox byte-exact via the dirty-then-restore oracle protocol, WITHOUT process relaunch.

**Architecture:** Engine owns memory authority (capture/decode/install/realize); Python SlotStore keeps slot/lineage/file authority (named-slot pointers → immutable checkpoints, atomic sandbox exchange). The handshake is file-based and request_id-correlated; failure NEVER relies on process exit codes (LaunchServices blindness, verified maclaunch.py).

**Tech Stack:** C99 engine, Python 3 session layer, pytest, bash gates.

**Spec:** §5 (teardown/caches), §8 (protocols/failure), §13 P2 (amended), §15 D1/D2/D7/D8. Master plan rev3: Key Interfaces handshake + protocol addendum, oracle protocol, Phase 2 row, M2.

**Repos:** engine `vs-p1b`, Annotated `p1b`. NEVER modify existing tests/goldens/corpus to pass; v1 index stays readable/migratable and ALL existing P1a Python tests stay green (r2 #7.4).

## Global Constraints

- Inherited master-plan constraints (quiescence, memcpy reals, decode-before-commit, invisible-only, no events on restore, no relaunch on normal path).
- Restore does NOT call initRoom / Runner_initFirstRoom; no Create/Room Start/Room End events.
- Teardown order per spec §5 + known gap fixes: free buffer pool, transfer static tables (no blind VM_reset), null exception pointers, walk array cycles before decRef.
- FILE-chunk ordering: invalidate pre-restore currentIni/cachedIni/handles/file-find during TEARDOWN (after sandbox swap), THEN install snapshot FILE chunk (spec §8.3 step 5 amended; P1a Runner_invalidateExternalFileState destroys dirty INI — must not run post-install).
- `select` is metadata-only: no recording flush, no audio suspend (r2 #4a). `snapshot` onto autosave: clean reject + notice + GUI disabled (r2 #4b).
- Loop-local reconciliation on BOTH restore paths: inputFrameCount=runner->frameCount, wasPaused=runner->paused, frame-time rebase, recorder truncate/re-anchor to 0..N-1 prefix (r2 #3, verified stack local loop.c:1303).
- Phase-2 oracle exemption: state dumps + DIGS + sandbox only; pixels activate Phase 3 (r2 #3.3).
- **Build/run convention (every task):** C tests: `cmake -S engine -B engine/build-test -DPLATFORM=cli -DBACKEND=sdl2 -DCMAKE_BUILD_TYPE=Debug -DENABLE_ASAN=OFF && cmake --build engine/build-test --target <target>`; "Run → FAIL" for a new target = "No rule to make target"; "Run → PASS" = build + `ctest --test-dir engine/build-test -R <test_name> -V`. ASan lifecycle tests use `engine/build-asan` (Debug+ENABLE_ASAN=ON, configured Phase 0). Python: `python3 -m pytest tests/<file> -q` from Annotated root. Corpus/oracle runs need the Release binary: `bash tools/build_engine.sh` first. Gates: `bash tools/gate_restore.sh`, `bash tools/gate_engine_regression.sh`.

## Review Focus

1. **No-op restore blindness** — oracle MUST dirty live state (N→N+C) before restoring to N; restoring at N proves nothing.
2. **Double-failure sandbox loss** — Step-6 fallback must restore the pre-Step-4 snapshot FIRST (restore.py:357 captures at entry; Step 4 already swapped).
3. **Stale loop locals** — inputFrameCount/wasPaused not reconciled → next snapshot frame_count wrong → _validate_log_pair crash.
4. **Dirty INI wiped** — invalidation after install destroys serialized dirty state; ordering is teardown-then-install.
5. **Stuck keys** — SDL edge-trigger: neutralization sequence before N+1 or held-key-release fails.


## Phase 1 carry-forward (final whole-branch review triage, 2026-12-07 — binding Phase-2 items)

Phase 1 (serializer core, capture-only) MERGED review-clean: engine vs-p1b 6c1f50a..406f16c (13 commits), Annotated p1b ..5e444e6. M1 gate green (Debug/ASan ctest 10/10, pytest 152/152, comparator 379 rows, leaks 0×4, regression 7/7 frames, restore 13/13, snapdump sample+donor, VSPC C/Python parity). Final review: 0 Critical; all Important fixed in one wave (ROOM finite validation, tile provenance tri-state, fresh evidence). These items were triaged Phase-2-follow-up and MUST be wired into Phase-2 task steps (do not let them die with the Phase-1 workspace):

**Install/restore design (Task 1/4 territory):**
- Decoded-object ownership handoff API: define explicitly BEFORE install consumes GraphDecoder output; correct graph.h root-string bulk-ownership contract drift (root RValue owned strings are not bulk-freed by the decoder).
- Restore copy-back must handle owned tile/tilemap copies (tilemapDataOwned/tileElementOwned persist-copies from R11) + rebind borrowed-unmutated to reloaded payloads; wire tileProvenance tri-state (0=borrowed-parsed/1=owned-dynamic/2=owned-persisted-parsed) drives the decision; preserve/rebind stable nonzero editor tile instanceIDs for owned persisted copies (redraw reassociation depends on them).
- runtime_layer_ownership.c free paths are the SINGLE ownership authority — teardown must route through them.
- capture_layers broadening symmetry: restore must interpret saved states of currently-non-persistent rooms symmetrically (T4b captures them).
- B4 (from Phase 0): applicationSurfaceId restore passes the SERIALIZED id explicitly + two-phase table build/swap (already in Task 4 Files).
- B1/B2 (from Phase 0): teardown uses the graph-walker census (already in Task 1); two-pass static install (already in Task 1).

**Decode/install preflight hardening (early Phase 2):**
- Donor-bound validation for script/object codeIndex + exact global-scope shape (exactly one proper global-scope struct; do not let the marker bypass closure).
- Global-scope closure silent normalization → install preflight rejects corrupt artifacts exactly.
- Owned-STRG decode normalization: install decides reject-vs-accept explicitly.
- Graph shell-alloc cap-edge negative test (fix landed; precise negative deferred as disproportionate — revisit if decoder API opens).
- Test hardening: encode-depth negative, mistyped-kind negative (379-row comparator covers the omission risk meanwhile).

**Harness/evidence hygiene:**
- Donor end-to-end test: add semantic richness floor (instanceCount>0, GRPH counts, vspc present, savedRoomCount) + hard-fail (not skip) when Release binary missing/stale in gate mode.
- Preflight error-code taxonomy: INCONSISTENT_STATE vs QUIESCENCE flattened at top level — correct before install automation consumes it.
- fetch_chunk-style stale diagnostics: pattern fixed in T4b wave; audit remaining bool-only APIs for reason channels.
- Oracle boundary DOCUMENTED: artifact bytes are NOT cross-run deterministic (host-measured fps/fpsReal are spec-mandated S state); correctness comparisons use DIGS/normalized projections ONLY. Host jid is non-semantic — rebind/recompute on install, never authoritative; confirm DIGS excludes/normalizes it.
- Non-POSIX temp-file race: SlotStore/concurrent writers need unique temp names + serialized commit ownership (single-CLI Phase-1 capture was accepted).
- T5-path-guard durable ctest regression (Phase-0 carry): add when the guard is generalized.
- find_strg_index O(strings×STRG): measure against the 250ms capture budget with real donor data before optimizing.
- Evidence bundles: capture summary lines self-containedly (pytest "N passed", comparator "N mutations passed"); note macOS leaks "not debuggable" limitation explicitly (ASan is primary memory evidence).

**Engine debt (NOT Phase 2 scope):** ED-1 nested-dispatch shared-scratch hazard filed in VoidStrangerRecomp docs/engine-debt.md — route to engine maintenance.

**Phase-1 interfaces Phase 2 consumes:** Runner_captureSemantic/vssnap_write_semantic/vssnap_read_semantic(path, const DataWin*)/SemanticSnapshot_free (capture_semantic.h); GraphEncoder/GraphDecoder/GraphWalker (graph.h; GRPH-first decode by fourcc, global closure +1 structInstances/+0 statics/0 globalScope); session/vssnap.py validate() (C-parity strict, UTF-8 byte caps) — SlotStore commit gate; snapdump JSON (never authoritative); VSSNAP1 10-chunk Phase-1 reader (exactly-10 strict subset; Phase 3/4 chunks require schema evolution per §3.4).

---

### Task 1: Ordered teardown/install + cache rebuilds (engine)

**Files:**
- Create: `engine/src/snapshot/install.c` (`Runner_installSemantic`), `teardown.c` (semantic teardown, NOT cleanupState/VM_reset reuse)
- Create: `engine/tests/test_install_teardown.c`
- Modify: `engine/CMakeLists.txt`, `engine/src/runner.h` (install/decl)

**Interfaces:**
- Produces: `InstallResult Runner_installSemantic(Runner*, const SemanticSnapshot*, const InstallPlan*)`; teardown frees in spec §5 order with gap fixes; **teardown discovers pure array cycles + reachable arrays/methods via the Phase-1 graph-derived census walker API (B1 carry-forward — NOT constructor-provenance-only, which cannot find live-runner cycles); struct-valued static selfVars restored via two-pass shell-allocate-then-populate (B2 carry-forward — forward static-to-static refs resolve)**; cache rebuilds: instancesByObject/ById, spatialGrid+collisionCells+query counters, cachedDrawables dirty flags, layer-element links validated, mouse room coords recompute.
- Consumes: Phase 1 decoder (detached validated graph only) + **Phase 1 graph walker census API (B1) + two-pass static install (B2)**.

- [ ] **Step 1: Failing test:** install→teardown×1000 on a population of REAL engine types (Instance/GMLArray/GMLMethod/RValue/DsGrid/GmlBuffer + real VMContext static/exception fields — same population design as Phase 0 Task 3, NOT synthetic) under ASan (alloc/refcount delta 0); **population INCLUDES pure array cycles discovered via the graph walker (B1) and struct-valued static selfVars with forward static-to-static refs (B2 two-pass)**; cache-rebuild assertions (instance lookup order, collision query ids); static-table transfer preserves staticInitialized; no events fired (event-counter assert).
- [ ] **Step 2: Build + run, verify FAIL:** `cmake --build engine/build-asan --target test_install_teardown` → "No rule to make target" (ASan tree + butterscotch_asan_opts INTERFACE target configured Phase 0 Task 3; link the opts target here too).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run, verify PASS:** `cmake --build engine/build-asan --target test_install_teardown && ./engine/build-asan/test_install_teardown` → exit 0, zero ASan reports (NO detect_leaks — macOS arm64 rc=134). Leak check: `cmake --build engine/build-test --target test_install_teardown && leaks --atExit -- ./engine/build-test/test_install_teardown` → 0 leaks, rc=0.
- [ ] **Step 5: Tamper:** skip buffer-pool free → `leaks --atExit` MUST report leaked blocks (rc=1) AND in-process alloc-delta assertion MUST fail → restore. (ASan alone cannot detect leaks on this platform.)
- [ ] **Step 6: Commit.**

### Task 2: Control-plane v2 + named-slot SlotStore (Python)

**Files:**
- Modify: `session/slots.py` (named_slots model: autosave/user-1..3 → checkpoint_id|null + selected_slot; append-only checkpoints ledger; v1 records coexist; capability bit; _clean_control_plane extended to ALL v2 files + staging)
- Create: `session/control_v2.py` (handshake file lifecycle, request_id correlation)
- Create: `tests/test_slots_v2.py`
- Modify: `session/vssnap.py` integration (validate on commit)

**Interfaces:**
- Produces: extend the EXISTING `SlotStore`/`SlotSession` in session/slots.py (NO phantom SlotStoreV2 class — Neon #6.4) with snapshot/load/select/autosave operations, `named_slots` index section, `control/` v2 file set per master-plan Key Interfaces; `--restore-lane=replay|semantic` flag.
- Consumes: session/vssnap.py validator; existing Sandbox atomic exchange.

- [ ] **Step 1: Failing tests:** snapshot writes NEW checkpoint + repoints named slot (old checkpoint immutable, ancestry intact); select is metadata-only (no flush — assert recording files untouched); snapshot onto autosave rejected with notice; v1 index still loads; all 114 existing P1a tests green; stale v2 control debris cleaned on startup.
- [ ] **Step 2: Run → FAIL:** `python3 -m pytest tests/test_slots_v2.py -q` → collection/import errors (module missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `python3 -m pytest tests/ -q` all green.
- [ ] **Step 5: Commit.**

### Task 3: 6-step restore handshake + D8 failure handoff (both repos)

**Files:**
- Modify: `engine/src/loop.c` (request.json v2 ops, restore_plan/decoded/swapped/committed/failed file handling at the control boundary; **v2 protocol gated behind new `--save-state-protocol v2` CLI flag — v1 remains DEFAULT so gate_restore.sh + test_slots_session.py keep passing unchanged**, Neon #6.3; extend `saveStateParseTestControlRequest` (loop.c:1267) to parse v1 AND v2 operations and allow boundary >= 0 for paused frame_count==0 capture, Neon #6.2)
- Modify: `engine/src/platformdefs.h` + `engine/src/cli/args.c` (`--save-state-protocol v1|v2`, default v1)
- Modify: `session/control_v2.py`, `session/slots.py` (staging, pre-Step-4 snapshot retention, rollback-before-fallback)
- Create: `engine/src/snapshot/failure_report.c` (failures/<stamp>/report.json + dump)
- Create: `tests/test_restore_handshake.py` (fault injection)

**Interfaces:**
- Produces: the 6-step protocol exactly as master-plan Key Interfaces; `restore_failed.json` request_id-correlated; failure report schema (slot id, stage, invariant, versions, hashes).
- Consumes: Tasks 1-2.

- [ ] **Step 1: Failing tests:** happy path all 6 files in order; decode-error → staged dir deleted, engine resumes untouched, response.error; late-failure fault injection (post-teardown surface alloc fail) → report+dump+restore_failed.json, controller restores pre-Step-4 sandbox THEN launches replay fallback; double-failure (fallback also fails) → user's pre-restore sandbox preserved.
- [ ] **Step 2: Run → FAIL:** `python3 -m pytest tests/test_restore_handshake.py -q` → failures (protocol files unimplemented).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** `bash tools/build_engine.sh && python3 -m pytest tests/test_restore_handshake.py -q` → all green.
- [ ] **Step 5: Commit.**

### Task 4: Loop-local reconciliation + time rebase + held-input neutralization + paused plumbing

**Files:**
- Modify: `engine/src/loop.c` (inputFrameCount/wasPaused/frame-time rebase on both restore paths; recorder re-anchor; **held-input neutralization via `pendingSemanticInputNeutralization` flag armed at install, executed at frame N+1 AFTER beginFrame (L2001-2003 memset would wipe edges installed at N) and live platformHandleEvents, BEFORE InputRecording_captureFrame/Runner_step — only entering unrecorded live control, not during playback; clear down/pressed/released/button arrays but PRESERVE lastKey/lastNonSaveStateKey/mouse->lastButton** (restoreNeutralizeInput's RunnerKeyboard_clear(VK_ANYKEY) zeroes them — verified runner_keyboard.c:136-137, Neon #10); paused test-control trigger; frame_count==0 policy)
- Modify: `engine/src/snapshot/install.c` (logical-time rebase: virtualTime*/gameStartTime/metaPauseRealtimeNanos)
- Create: `engine/src/snapshot/capture_surfaces_meta.c` (**layer-3 adapter**: SURF metadata-only capture — slots/tombstones/dims/applicationSurfaceId, NO pixels; Phase 3 adds pixel payloads; implements the `installSurfaces` InstallPlan callback — slot-table structure restore keeping modernGl->surfaceDepth in sync, Neon #17 + confirm N3.2). **B4 carry-forward: restore passes the SERIALIZED applicationSurfaceId explicitly (NOT the runner's ambient current id), and uses TWO-PHASE table build/swap (build the new color/FBO+depth tables fully BEFORE destroying the old — failure cannot strand the live table; the Phase-0 spike helper destroyed old tables before the fallible glCreateSurface loop).** + Modify `engine/src/gl_common/gl_common.c` / `engine/src/gl/gl_renderer.c` / `engine/src/renderer.h` (reset/restore helper). **install.c (layer-2) only CALLS the InstallPlan->installSurfaces callback — no direct GL calls in layer-2**, Neon confirm N3.2.
- Create: `engine/tests/test_loop_reconciliation.c`

**Interfaces:**
- Consumes: P1a restoreCaptureHeldInput/restoreNeutralizeInput/restoreEmitNeutralizedReleases (verified exist in loop.c); Task 1 install.
- Produces: reconciled loop state post-restore; surface slot-table STRUCTURE restore (slots/tombstones/dims/applicationSurfaceId, no pixels).

- [ ] **Step 1: Failing test:** dirty-then-restore: after restore inputFrameCount==runner->frameCount (next snapshot frame_count correct); held key at snapshot → neutralized release survives beginFrame and is emitted before N+1 step; lastKey/lastNonSaveStateKey/mouse->lastButton PRESERVED through neutralization; paused capture (both kinds) resumes in same kind; surface_exists/surface_create ids exact post-restore. **B4 fault-injection (review #1 confirmation): restore with a serialized applicationSurfaceId DIFFERENT from the runner's ambient current id → the serialized id wins (not ambient); a glCreateSurface failure mid-rebuild leaves the OLD table intact (two-phase build/swap, no stranded live table).** **Plus Review Focus #4 FILE-chunk tests (Neon #13.4):** (a) dirty currentIni survives capture→dirty→restore without flushing during capture; (b) teardown invalidation runs BEFORE FILE-chunk install (post-restore reads see restored sandbox, dirty INI intact); (c) capture with active file_find/open handles hard-fails. **Plus P2 DIGS/tamper controls (master-plan L104):** persistent-room digest, sandbox-mismatch tamper, invisible-lineage tamper (VSPC audit digest mismatch → comparator red).
- [ ] **Step 2: Build + run → FAIL:** `cmake --build engine/build-test --target test_loop_reconciliation` → "No rule to make target".
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Build + run → PASS:** `cmake --build engine/build-test --target test_loop_reconciliation && ctest --test-dir engine/build-test -R loop_reconciliation -V` → passed.
- [ ] **Step 5: Commit.**

### Task 5: Cold-start semantic boot + autosave trigger + oracle protocol integration

**Files:**
- Modify: `engine/src/platformdefs.h` + `engine/src/cli/args.c` (`--restore-semantic-snapshot <path>` AND **`--dump-post-frame-json <pattern>` + `--dump-post-frame <N>` frame selector — post-full-frame boundary dump + DIGS emission at loop.c:2593; P1a's --dump-frame-json fires PRE-draw at L2318 and never runs for frame N post-install, so the semantic oracle needs this new flag**, Neon #11.1 + confirm N6c)
- Modify: `engine/src/loop.c` (install after Runner_create INSTEAD of Runner_initFirstRoom; **Phase 2 cold-start is headless/NoopAudioSystem-only — windowed/null-device cold-start parity moves to Phase 4 Task 2 when loadedAudioGroupMask + maPlaySound bounds-check exist**, Neon #11.2; autosave trigger: room transition OR 60s stepped play at quiescent boundary, emits autosave op; gated off by default until Phase 4)
- Modify: `session/slots.py` (start(resume=True) stages sandbox + launches with flag; **SlotSession(restore_lane="semantic") explicitly passes `--save-state-protocol v2` to the engine**, Neon confirm N6c)
- Modify: `session/oracle_corpus.py` (semantic lane: dirty-then-restore protocol using --dump-post-frame-json; P1a goldens untouched)
- Create: `tests/test_cold_start.py`

**Interfaces:**
- Consumes: Tasks 1-4; corpus title-screen/mid-room-movement/file-mutating-event/held-key-release recordings (exact corpus.json IDs — Neon #18; existing, unmodified).
- Produces: M2 gate evidence.

- [ ] **Step 1: Failing tests:** cold-start resume parity (relaunch → exact checkpoint state, zero Create events); semantic oracle lane green on title-screen + mid-room-movement + file-mutating-event + held-key-release (state dumps + DIGS + sandbox byte-exact vs uninterrupted reference AND golden); autosave trigger fires on room transition + 60s (unit, gated).
- [ ] **Step 2: Run → FAIL:** `bash tools/build_engine.sh && python3 -m pytest tests/test_cold_start.py -q` → failures (flag/boot path missing).
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run → PASS:** semantic corpus subset + `python3 -m pytest tests/ -q` + `bash tools/gate_restore.sh` (replay lane 13/13) + `bash tools/gate_engine_regression.sh`.
- [ ] **Step 5: Commit.**

---

## Phase 2 gate (M2)

Oracle protocol green on the four entries (state/DIGS/sandbox; pixels deferred); cold-start parity (headless); D8 fault-injection handoff + double-failure rollback proven; P1a replay lane 13/13 (v1 default protocol untouched); regression gate PASS; all 114 P1a Python tests green; FILE-chunk ordering + P2 DIGS/tamper controls proven. Contrarian review per task + whole-phase review.
