# VoidStrangerAnnotated P1b — Semantic Snapshots Design

**Status:** design spec for the P1b phase · 2026-12-02  
**Audience:** builder/owner reviewers  
**Scope:** design only. No implementation is authorized by this document.  
**Decisions:** §15 owner answers recorded 2026-12-04 (D1–D5, D7, D8 owner-resolved; D6 RESOLVED = authentic dropped; D9 GUI owner-resolved; D2 cadence + D3 concrete budget proposed).

P1a shipped replay-based save states on the butterscotch fork: F9 quicksave, F10 quickload, F11 rewind, strict v2 input/time artifacts, atomic sandbox exchange, process-relaunch fast-forward restore, truthful input handback, best-effort audio realization, and a strict 13-entry oracle corpus. That system is correct but structurally interim: restore cost and recording memory grow with session length, the process is replaced, and `authentic` meta-visibility is rejected because replay boot semantics are part of its evidence model.

P1b replaces the restore mechanism, not the correctness contract. A save-state slot must become a semantic snapshot of the live runner plus the same immutable sandbox file-state, branch lineage, and oracle evidence. Restore must be in-process, immediate, and exact. Replay remains useful as provenance, fallback, migration, and oracle infrastructure; it is no longer the authority for an already-captured state.

The owner-ratified constraints from the master design remain binding:

- **Q-A:** meta-system visibility is a toggle. `invisible` is the default and forges consistent file/time lineage so the game never notices a rewind; `authentic` intentionally lets the game detect and react, including demon-court judgment.
  *(Amended 2026-12-04, §15 D6: `authentic` dropped by owner; `invisible` is the only mode. Original Q-A ratified the toggle 2026-11-30.)*
- **Q-B:** completion scope is everything documented, phased.
- **Q-C:** completion is a union-of-experiences ledger across branches, honest about forced vs earned events.
- Unannotated gameplay must remain byte-identical to the verified baseline runtime. A save-state feature that perturbs the vanilla sim is a failure even if it looks right.

## 1. Evidence base

This spec is grounded in the fork engine as pinned by VoidStrangerAnnotated after P1a, especially:

- `engine/src/runner.h`: the full `Runner` struct at lines 675-960; nested runtime view/camera/background/layer/particle/ds/buffer/file types; `SavedRoomState`.
- `engine/src/instance.h`: exact `Instance` layout, struct-refcount mode, `Instance_copyFields` ownership semantics.
- `engine/src/vm.h`, `vm.c`, `rvalue.h`, `gml_array.h`, `gml_method.h`: BC17/WAD17 static variables, array copy-on-write owner tokens, refcounted array/method/struct object graph, global scope storage.
- `engine/src/loop.c`: exact frame and save-state control boundary.
- `engine/src/runner.c`: `initRoom`, persistent-room state transfer, `cleanupState`, `Runner_reset`, cache lifecycles.
- `engine/src/audio_system.h` and `audio/miniaudio/ma_audio_system.h`: semantic virtual voice table and backend-owned realization state.
- `engine/src/renderer.h`, `gl_common/gl_common.h`, `gl/gl_renderer.h`: mutable draw state, surface table/pixel readback/upload, GPU state split.
- `engine/src/input_recording.h/c`: v2 input/time artifact lessons and existing frame-boundary capture.
- `session/sandbox.py`, `session/lineage.py`, `session/restore.py`, `session/slots.py`: immutable content-addressed artifacts, atomic tree exchange, lineage forging, slot ownership.
- `docs/p1a-restore-proof.md`, `docs/p1a-playtest.md`, and the P0/P1a final consolidation: current strict contract and accepted residuals.

### 1.1 Feature-use evidence in Void Stranger

The decompiled donor scan matters because it lets P1b be VS-scoped without becoming silently lossy:

| Feature family | Observed use in decompiled GML |
|---|---:|
| surfaces | 330 calls / 78 files |
| shaders | 134 / 35 |
| `ds_list` | 1690 / 365 |
| `ds_grid` | 3420 / 575 |
| `ds_map` | 5 / 3 |
| `mp_grid` | 74 / 29 |
| INI | 101 / 8 |
| gamepad | 32 / 4 |
| `randomize` | 70 / 53 |
| date/time | 45 / 6 |
| cameras | 10 / 4 |
| physics / `phy_*` | no evidence |
| particle builtins | no evidence |
| vertex builtins | no evidence |
| `call_later` | no evidence |
| buffer async | no evidence |
| `file_text_open*`, `file_bin_open*`, `file_find*` | no evidence |
| audio emitters / streams | no evidence |
| dynamic sprite/font creation from surfaces | no evidence |
| `ds_queue`, `ds_stack`, `ds_priority` | no evidence |
| `buffer_*` | only transient `csv_to_grid_sgm3`/`buffer_load` use (18/1) |

Design consequence: P1b implements the general serializer for the object graph, instances, ds structures, buffers, mp grids, INI state, input, RNG/time, layers/tilemaps, surfaces, and semantic audio. It must **hard-fail capture with a named unsupported-state diagnostic** if a nonempty/active physics, particle, vertex, async-file, open-file, `call_later`, stream, or emitter state appears, unless that family has deliberately been implemented. Silent exclusion is a correctness bug.

## 2. Exact capture boundary

The snapshot boundary is the existing post-full-frame save-state boundary in `loop.c`:

1. frame start writes host `runner->deltaTime`;
2. keyboard/mouse/gamepad begin-frame state is cleared and platform input is pumped/shielded;
3. playback input and time apply;
4. input/time recording capture the pre-step environment;
5. `Runner_step` runs the complete ordered sim step;
6. the audio system updates with the frame delta capped to 100 ms for fades;
7. dumps/draw/present execute;
8. pending room changes are handled;
9. `TimeRecording_finishFrame` attributes all entropy through the end of the iteration;
10. only then does save-state control flush/request/wait.

At that point normal execution has no active bytecode interpretation: `vmContext->currentCallFrame == nullptr`, `vmContext->stack.top == 0`, `vmContext->envStack == nullptr`, no active exception frame, and no in-flight event iteration snapshot. P1b capture must hard-assert that quiescence rather than serializing half a call frame.

The same boundary is required for restore commit. This is not merely convenience: input edge arrays, room-transition state, randomize attribution, audio fade advancement, and file writes all have different meanings at intermediate points. Capturing anywhere else would create a second semantics.

Paused capture is supported (§15 D1, owner-resolved 2026-12-04: "we should be able to take a 'shot' of the game even if paused"). The snapshot is taken at the same inter-frame quiescent boundary with `runner->paused == true` serialized as state; restore resumes paused. No mid-step or mid-pause boundary is invented. The oracle corpus must add a paused capture/restore parity lane. The earlier reject/defer interim rule is overruled.

## 3. Serialization architecture

### 3.1 Options considered

| Option | Strengths | Fatal weaknesses | Verdict |
|---|---|---|---|
| Raw memory/struct dump + pointer fixup | Fast; superficially simple | Compiler-layout-dependent; endianness/word-size fragile; stb_ds headers sit outside arrays; nested ownership/refcount graph is not a tree; pointers into parsed `data.win`, backend objects, and borrowed room data are meaningless; no safe schema evolution | Reject |
| Pure schema'd JSON | Debuggable; strict parsing already proven by v2 artifacts | Enormous/slow for instances, grids, surfaces; base64 pixel payloads dominate; floating-point and bytes become text awkwardly; cyclic/shared object identity still needs a graph layer | Reject as primary artifact |
| Schema'd binary graph + JSON metadata + binary large-object chunks | Exact, compact, versioned, endianness-independent, fast; supports cycles/shared identity; keeps human-auditable manifest; large surfaces/buffers compress well | Requires a real encoder/decoder and strict validation | **Chosen** |
| Existing emulator-style memory snapshot library | Mature formats | None understands butterscotch ownership, stb_ds, GML object identity, renderer/audio virtualization, or sandbox lineage | Reject |

### 3.2 Container format: `VSSNAP1`

A semantic memory artifact is one immutable content-addressed binary object named by SHA-256. The format is a chunked little-endian container:

```text
magic        "VSSNAP1\0"          (8 bytes)
header_len   u32                  (little-endian)
header       UTF-8 JSON metadata  (header_len bytes)
chunk_count  u32
directory    chunk_count entries: fourcc, schema_version, flags,
             uncompressed_size, compressed_size, sha256, offset
payloads     concatenated chunk payloads, optionally deflate-compressed
```

Rules:

- All integer widths are explicit. All floating-point values are IEEE-754 little-endian. `GMLReal` is canonically encoded as f64 on the desktop target; the header records source real width and rejects a conversion it cannot perform exactly.
- The container is endianness-independent by construction. No host struct layout is serialized.
- Unknown chunks, unknown chunk versions, duplicate chunks, trailing garbage, inconsistent sizes/hashes, non-finite values where finite values are required, invalid enum values, and unresolved object references are hard decode errors.
- Compression is per chunk using the already-vendored miniz/zlib primitives. Small semantic chunks may be stored uncompressed; surface/buffer chunks default to compressed. Compression never changes canonical bytes: hashes are over uncompressed payloads.
- The JSON header is metadata, not state: format version, engine commit/pin, donor data.win hash, WAD version, real width, capture frame, capture lane, meta-visibility mode, chunk list, semantic feature flags, and artifact provenance. State decode must not depend on free-form metadata.
- Writes are temp-file + fsync + atomic rename, matching the v2 artifact and sandbox object-store lessons.
- A `snapdump` diagnostic tool can render chunks to JSON for inspection, but JSON is never the authoritative interchange.

Initial chunk set:

| Fourcc | Contents |
|---|---|
| `META` | canonical binary header/version/feature flags |
| `TIME` | logical time environment, RNG, entropy provenance |
| `INPT` | keyboard/mouse/gamepad persistent and boundary state |
| `ROOM` | current room identity, order, views, cameras, backgrounds, layer/tile state, saved persistent rooms |
| `INST` | instance/struct/global object graph roots and self-vars (pure `(kind, graph_id)` references into `GRPH`; NO inline object definitions) |
| `GRPH` | snapshot-wide intern/definition tables (dense strings[]/arrays[]/methods[]/structs[]/instances[]) + global refcount-closure metadata. **Written LAST at capture; read FIRST at decode by fourcc directory lookup regardless of directory position.** *(Added 2026-12-06, P1 review #2: cross-chunk identity requires a single snapshot-wide table, not per-chunk inline definitions.)* |
| `DSCR` | ds pools, buffers, mp grids |
| `AUDI` | semantic voice table, counters, listener/group/master state, emitters |
| `RNDR` | renderer/GML-visible draw state and backend-independent GPU state |
| `SURF` | surface slot table, dimensions, tombstones, pixel payload references |
| `FILE` | open INI parse state and file-cache state, not host file handles |
| `VSPC` | Void-Stranger-specific semantic policy data: DYNAMIC capture-time SHA-256 audit digest of the 18 `ds_player_info` lineage cells (controller verifies memory-vs-`save.vs` agreement; no static coordinates, no patching inputs — authentic dropped, §15 D6). *(Amended 2026-12-04 per Neon review #15.6.)* |
| `DIGS` | final canonical state digest inputs for oracle/debugging |

The chunking is dependency ordered for humans only. **Decode reads `GRPH` FIRST by fourcc directory lookup (regardless of its directory position — it is written last at capture), builds the snapshot-wide intern tables, validates every reference across INST/DSCR/ROOM, and reconstructs refcounts ONCE globally (+1 per structInstances entry, +0 for staticStructs[i]/staticParent, 0 registry ref for globalScopeInstance); only then does it instantiate state.** No chunk may emit inline object definitions across chunk boundaries — all object identity resolves through GRPH.

### 3.3 Identity-preserving GML object graph

The core serializer is not a field copier. It is a graph encoder with intern tables:

- `instances`: live room instances, saved persistent-room instances, struct instances, `globalScopeInstance`, static structs. Each gets a stable graph id; references are ids, never addresses.
- `arrays`: every `GMLArray` gets an id before encoding its contents, allowing self-reference/cycles.
- `methods`: every `GMLMethod` gets an id before encoding referents.
- `strings`: byte strings are interned where useful but ownership remains per-RValue; interning must not merge mutable ownership semantics.
- numeric instance references remain numeric ids. `RVALUE_STRUCT` and method/struct/array pointer references are graph ids.

`RValue` schema covers exactly `RVALUE_UNDEFINED`, `RVALUE_STRING`, `RVALUE_INT32`, `RVALUE_INT64`, `RVALUE_BOOL`, `RVALUE_REAL`, `RVALUE_ARRAY`, `RVALUE_METHOD`, `RVALUE_STRUCT`, `RVALUE_ASSETREF`, plus `ownsReference`, `gmlStackType`, and `assetRefType`. The restore decoder validates combinations instead of blindly trusting them.

Reference counts are reconstructed from serialized strong references plus registry/implicit references. They are not trusted payload data. If reconstruction cannot reproduce a positive count required by the object graph, decode fails. `pinned` and registry membership remain semantic state because they affect garbage collection.

Arrays require special care:

- Encode `GMLArrayType` (`GML_LEGACY_ARRAY` or `GML_MODERN_ARRAY`), exact row/flat shape, elements, and owner token.
- BC17 owner tokens are opaque in the type system but are numeric scope tokens in practice, normally an instance id cast through `BREAK_SETOWNER`. The schema encodes null vs u64 token. A genuinely pointer-shaped legacy owner is outside the VS/WAD17 lane and hard-fails rather than guessing.
- Nested arrays preserve sharing. There is no eager deep-copy. Copy-on-write behavior depends on identity, owner token, and reconstructed refcount.

Methods:

- Script methods encode `codeIndex` + `boundInstanceId`.
- Builtin methods encode a stable builtin identity obtained by reverse lookup in the VM builtin registry; raw `BuiltinFunc` addresses are runtime-only. Ambiguous or unknown builtins hard-fail.
- Unresolved methods encode `unresolvedName` + `boundInstanceId`.
- Shared method identity must round-trip; two references to one method must not become two methods.

### 3.4 Version compatibility policy

`VSSNAP1` is not a promise of cross-engine compatibility. A snapshot is valid only for the exact donor data.win hash plus a compatible engine schema. The header carries an engine semantic-schema version independent of the engine commit. Compatible means same donor, same semantic major version, same real-width policy, and no removed required feature chunk.

Forward/backward migration is explicit, never implicit. P1a replay artifacts are not memory snapshots and cannot be decoded as `VSSNAP1`; see migration in §13.

## 4. Runner state inventory

Verdicts used below:

- **S** — serialize semantic state.
- **D** — derive/rebuild on restore; not payload.
- **R** — rebind to existing process/backend object; runtime-only pointer.
- **C** — configuration/provenance; preserve or reapply as metadata, not memory bytes.
- **A** — assert quiescent/empty/inactive for the VS-scoped lane; hard-fail otherwise.
- **X** — exclude/reset because transient or host-specific.

### 4.1 Ownership, backends, immutable data, and derived event caches

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `dataWin` | R | Parsed donor asset, immutable process object; identity/hash validated. |
| `vmContext` | R | VM infrastructure survives; semantic VM substate handled separately. |
| `renderer` | R | Renderer object survives; semantic render state in §7. |
| `fileSystem` | R | Backend/session object survives. |
| `audioSystem` | R | Backend object survives; semantic audio in §8. |
| `currentRoom` | D | Rebind from serialized `currentRoomIndex` after room payload is loaded. |
| `physics` | A/R | VS scan has no physics use; assert no live world state. Infrastructure reinitialized if present. |
| `physicsResources` | A/R | Same. |
| `physicsRooms` | A/R | Same. |
| `eventSlotMap` | D | Precomputed once from data.win. |
| `eventTable` | D | Precomputed once from data.win. |
| `assetsByName` | D | Precomputed asset lookup. |
| `objectsWithAnyEventOfType` | D | Derived from object event table. |
| `flattenedCollisionEvents` | D | Derived inheritance cache. |
| `eventDispatchInstances` | A/D | Scratch array; empty at boundary, rebuilt lazily. |
| `instanceSnapshots` | A/D | LIFO event iteration scratch; must be empty at boundary. |
| `spatialGrid` | D | Rebuild from room dimensions and live instance positions/masks. |
| `collisionQueryCounter` | D | Reset/rebase consistently with rebuilt per-instance query ids; not GML-visible. |

### 4.2 Core simulation and room state

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `currentRoomIndex` | S | Required to rebind `currentRoom`. |
| `currentRoomOrderPosition` | S | Can derive but serialize/validate to preserve exact room-order semantics. |
| `instances` | S | Serialize exact array order, object identities, and all instance contents. Iteration order is observable. |
| `instancesByObject` | D | Rebuild from live instances/object inheritance. |
| `instancesByExactObject` | D | Rebuild from exact object indices. |
| `instancesById` | D | Rebuild for live/saved/struct instances exactly as creation/persistent-room machinery does. |
| `pendingRoom` | S/A | Normally `-1` at boundary after room handling. Serialize if representable; hard-fail if a transition is still in flight in a way that violates quiescence. |
| `gameStartFired` | S | Prevents duplicate Game Start. |
| `frameCount` | S | Exact post-step frame number; oracle numbering depends on it. |
| `nextInstanceId` | S | Future instance ids are GML-visible and lineage-significant. |
| `views` | S | Full `RuntimeView[8]`: `enabled`, `portX/Y`, `portWidth/Height`, `cameraId`, `surfaceId`. |
| `defaultCameras` | S | Full room-scoped camera array, including matrices. |
| `userCameras` | S | User cameras are global across rooms, unlike default cameras. |
| `surfaceCamera` | S | Camera state used when rendering to surfaces. |
| `guiCamera` | S | GUI camera state. |
| `backgrounds` | S | All mutable legacy background state. |
| `backgroundColor` | S | Runtime-mutable BGR value. |
| `drawBackgroundColor` | S | Runtime-mutable flag. |
| `tileLayerMap` | S | Depth -> `TileLayerState` offsets/visibility. |
| `runtimeLayers` | S | Full ordered runtime layer array and owned elements; details in §4.8. |
| `nextLayerId` | S | Future dynamic layer/element ids are observable. |
| `nextLayerDrawOrder` | S | Ties/order affect rendering. |
| `deferInstanceDepthChanges` | A | Should be false outside room initialization. |
| `deferredInstanceDepthChanges` | A | Empty at boundary. |
| `savedRoomStates` | S | Every initialized persistent-room state, including saved instances and visual/layer state. |
| `viewCurrent` | D/X | Draw-pass transient; reset/rebuild. |
| `viewsEnabled` | S | Runtime global view toggle. |

### 4.3 Input state

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `keyboard` | S | Serialize full `RunnerKeyboardState`: `keyDown`, `keyPressed`, `keyReleased`, `keyMap`, `lastKey`, `lastNonSaveStateKey`, `lastChar`, `string`, `stringLen`. Edge arrays are transient but harmless because the next normal begin-frame clears them; down/map/string state is essential. |
| `mouse` | S | Serialize `RunnerMouseState`: coordinates, buttons, wheel, current/last button. `roomX/roomY` are an observational cache and are validated/recomputed after camera restore. |
| `gamepads` | S | Serialize every `GamepadSlot`: connectivity, jid-independent semantic metadata (`description`, `guid`), previous/down/pressed/released, values, axes, deadzone, threshold, plus `connectedCount`. Host `jid` is not semantic; rebind/recompute. |

P1a's conservative held-physical-input residual remains real for live hardware across an instantaneous restore: SDL cannot portably manufacture a fresh keydown for a key physically held while state was replaced. Semantic snapshots remove the replay-specific synthetic-stuck-key problem but not hardware epistemology. The first post-restore frame uses the serialized logical input state. **SDL events are edge-triggered: SDL never emits KEYUP for a key it never saw go down, so "subsequent live pumps converge naturally" is false** — in-process restore MUST run P1a's exact neutralization sequence (restoreCaptureHeldInput → restoreNeutralizeInput → live-pump/neutral → restoreEmitNeutralizedReleases, prior art in loop.c) before frame N+1, or keys held at snapshot time stay synthetically stuck and the held-key-release corpus lane fails. *(Amended 2026-12-04 per Neon review #5.3.)*

### 4.4 Application surface, window, and presentation scalars

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `appSurfaceEnabled`, `appSurfaceAutoDraw`, `usingAppSurface` | S | GML-visible/application-surface behavior. |
| `applicationWidth`, `applicationHeight` | S | Logical surface size. |
| `oldApplicationWidth`, `oldApplicationHeight` | S | Resize semantics. |
| `widescreenExtraWidth`, `widescreenExtraHeight` | D | Recomputed from launch widescreen config each frame. |
| `displayScaleX`, `displayScaleY` | D | Recomputed by frame/window pipeline. |
| `freeCamPanX`, `freeCamPanY`, `freeCamZoom` | C | Debug/visual-only; preserve for UX but excluded from vanilla-sim oracle. |
| `applicationSurfaceId` | D/S | Logical id is serialized; native surface is reconstructed. Validate renderer's restored slot matches. |
| `renderGameW`, `renderGameH` | D | Last-frame render dimensions; recomputed on next draw. |
| `viewportX/Y/W/H` | D | Window letterbox cache; recomputed. |
| `currentCursor`, `cursorSprite`, `cursorSpriteSubimage` | S | Cursor sprite/state are game-visible. Host cursor is reapplied. |
| `windowTitle` | S/C | Preserve title string and reapply through callback. |

Platform callback fields — `setWindowTitle`, `getWindowSize`, `setWindowSize`, `getWindowPosition`, `setWindowPosition`, `getDisplaySize`, `setVSync`, `windowHasFocus`, `getWindowFullscreen`, `setWindowFullscreen`, `setCursor` — are **R**: process-owned function pointers, never serialized.

### 4.5 Loop/debug/draw controls

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `shouldExit` | A | Must be false at capture; a terminating game is outside snapshot semantics. |
| `paused` | S | Preserve pause state; paused capture is supported (§15 D1, owner 2026-12-04) — snapshot at the quiescent boundary with `paused=true`, restore resumes paused. |
| `debugMode` | C/S | Preserve mode for environment continuity; not donor sim state. |
| `drawEnabled` | S | Runtime draw gate. |
| `forceDrawDepth` | S | Draw-order override state. |
| `applyOffsetForPrimitives` | S | Primitive drawing compatibility state. |
| `forcedDepth` | S | Runtime override value. |
| `cachedDrawables` | D | Rebuild from instances/layers/particles. |
| `drawableListStructureDirty` | D | Set dirty on restore. |
| `drawableListSortDirty` | D | Set conservatively on restore. |
| `structInstances` | S | Registry membership/order and struct identities matter for lifetime/sweep behavior. Registry indices are rebuilt. |
| `disabledObjects` | S/A | Launch-config object-disable list (runner.h:782), freed by cleanupState (runner.c:2164) but absent from the original inventory — teardown must preserve it or assert empty (Neon r1 #16.1). |

### 4.6 Time, RNG, recording-control state

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `deltaTime` | S | Exact frame delta observed at the boundary. |
| `virtualTimeEnabled`, `virtualTimeFrameLocked`, `virtualOsTimeMs`, `virtualSessionNanos`, `virtualTimeReleaseRealtimeNanos`, `virtualTimeReleaseMonotonicNanos` | D/S logical | Do not blindly copy control fields. Serialize the **logical** time base: delta, epoch ms, session ns. Restore anchors a free-running virtual clock at that base regardless of whether capture happened live or under playback. |
| `virtualAudioPositions`, `virtualAudioPositionsActive` | D | Rebuilt/retired as control channels; semantic audio state is serialized in `AUDI`. |
| `virtualRandomizeSeeds`, `virtualRandomizeSeedCursor` | D | Playback-control channel, not branch state after restore. |
| `observedRandomizeSeeds` | X/D | Recording scratch for current frame; empty/reset at boundary. |
| `timeEventRecordingEnabled` | C | Recording-plane configuration, not donor sim state. |
| `virtualFpsWarningEmitted`, `virtualFpsRealWarningEmitted` | X | Warning latch only; reset/recompute. |
| `gameSpeedOverride` | S | Runtime `game_set_speed` state affects future frame pacing. |
| `fps`, `fpsReal` | S policy | Both are GML-visible observations. Serialize current values for boundary continuity; validate how/when the next frame recomputes them. |
| `fpsWindowStartNanos`, `fpsWindowStartFrame`, `fpsRealFrameStartNanos` | D | Host measurement windows must be rebased, never copied as old host timestamps. |
| `gameStartTime` | D | Rebase host monotonic offset so logical session time continues; never copy raw nanos. |
| `metaPauseRealtimeNanos` | D | Rebase/derive within the restored virtual-time regime. |
| `random` | S | Full `Random` state: 16 uint32 lanes plus index. |
| `initialRandomSeed` | S provenance | Preserve exact boot/branch seed provenance. |
| `fixedSeedMode` | C | Launch/test compatibility mode. |
| `randomizeEntropyEnabled` | S/C | Preserve whether randomize is live, dead, or artifact-driven in this branch. |

Time policy follows the master design: restore resumes the game's perceived clock from the snapshot time base; it does not pin future frame pacing. The strict oracle's claim remains exact state reproduction under controlled continuation, not identical wall-clock futures.

### 4.7 Builtin pools and scalar runtime state

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `dsMapPool` | S | Full sparse pool including tombstone slots, key order as observable, string keys, RValue graph values. |
| `dsListPool` | S | Full slots and `freed` tombstones; id reuse behavior depends on positions. |
| `dsQueuePool` | S | Same even though VS scan shows no use. |
| `dsStackPool` | S | Same. |
| `dsPriorityPool` | S | Same; each item includes depth + RValue. |
| `dsGridPool` | S | Width/height/every cell/tombstones. `ds_player_info` is load-bearing. |
| `gmlBufferPool` | S | For each valid slot: bytes, `size`, `position`, `usedSize`, `alignment`, `type`, `isValid`. Implement despite mostly transient VS use. |
| `mpGridPool` | S | `inUse`, origin, cells dimensions/cell size, all cell bytes. |
| `vertexFormats`, `newVertexFormat`, `vertexFormatBit`, `currentVertexFormatId`, `vertexBuffers`, `vertexBufferCount` | A | No donor use found. If any live/nonempty state exists, hard-fail as unsupported in P1b rather than silently dropping native/CPU vertex data. |
| `particleSystemPool`, `particleTypePool` | A | No donor use found. Types/particles are plain data in principle, but P1b scope does not implement them unless a corpus lane proves need; nonempty state hard-fails. |
| `audioEmitters` | A/S | No donor use found. Structure is plain (`active`, position/velocity/falloff/gain/pitch/voices), so implement if trivial; otherwise empty-pool assertion. |
| `mpPotMaxrot`, `mpPotStep`, `mpPotAhead`, `mpPotOnSpot` | S | Motion-planning globals. |
| `dateTimeLocal` | S | Date/time timezone semantics. |
| `mathEpsilon` | S | Comparison behavior. |
| `lastMusicInstance` | S | Legacy audio handle. |
| `score`, `lives`, `health` | S | Legacy globals. |
| `osType` | C/S | Preserve reported OS type; normally launch config. |
| `collisionCompatibilityMode` | S | Collision semantics. |
| `guiWidth`, `guiHeight` | S | GUI layout semantics. |
| `surfaceStack` | S/A | Serialize exact stack contents/depth semantics. In normal post-frame state it should be empty or at the application-surface invariant; any unusual state must be representable or hard-fail. |
| `inGuiPass`, `guiPassW`, `guiPassH`, `guiPassPortW`, `guiPassPortH`, `guiPassTarget` | A/D | Draw-pass transients. Assert not in GUI pass; reset/rebuild. |

### 4.8 File, async, process, and external-effect state

| Exact field(s) | Verdict | Rationale |
|---|---|---|
| `currentIni`, `currentIniPath`, `currentIniDirty` | S/A | Serialize parsed `IniFile` sections/keys/values exactly when open across the boundary; otherwise assert closed/null. Dirty data must not be flushed as a side effect of snapshotting. |
| `cachedIni`, `cachedIniPath` | S/D | Serialize cache identity/content if present, or derive from restored sandbox. Cache affects behavior/performance and can carry recently closed parse state. |
| `openTextFiles` | A | No donor use. Any open handle hard-fails capture in P1b. |
| `openBinaryFiles` | A | No donor use. Host `FileSystem` handles are not serializable; any open handle hard-fails. |
| `fileFindResults`, `fileFindPosition` | A | No donor use. Active enumeration hard-fails. |
| `callLaterEntries`, `nextCallLaterId` | A/S | No donor use. Entries are plain id/active/repeat/period/elapsed plus callback RValue and can be serialized generally if implemented; otherwise nonempty hard-fail. Counter must still round-trip if nonzero. |
| `asyncLoadMapId`, `eventDataMapId` | S | Preserve special ds-map ids/counters; validate referenced maps. |
| `asyncBufferGroupName`, `asyncBufferGroupActive`, `asyncBufferGroupOps`, `asyncSaveLoadQueue`, `asyncBufferNextRequestId` | A/S | No donor use. In-flight async operations are outside P1b; hard-fail if active/queued. Counter is serialized for id continuity. |
| `xboxAccountPickerPendingId`, `xboxAccountPickerPadIndex`, `xboxAsyncIdCounter` | A/S | Pending picker unsupported; counters serialized. |
| `pendingWorkingDirectory`, `pendingLaunchParameters` | A | Must be null; game-change is process-scale, not snapshot state. |
| `gameArgs`, `programDirectory` | C/R | Immutable launch/provenance; no memory payload. |
| `audioOutputSuppressed` | X/D | Fast-forward control-plane state, not interactive semantic state. Should be false at capture/restore commit. |
| `requestedMasterGain` | S | Tracks `audio_master_gain` requests and is required to restore output level. |

### 4.9 Instance inventory

Every live instance, persistent-room saved instance, struct, static struct, and `globalScopeInstance` serializes the exact `Instance` semantic fields:

| Exact field(s) | Verdict | Notes |
|---|---|---|
| `instanceId` | S identity | Stable public identity for normal instances; internal identity for structs. |
| `objectIndex` | S | `-1`/`STRUCT_OBJECT_INDEX` distinguishes structs. |
| `roomIndex` | S | Required for persistent travelers/saved rooms. |
| `refCount` | D validate | Struct count reconstructed from graph + registry; validate consistency. |
| `pinned` | S | Prevents struct GC. |
| `structRegistryIndex` | D | Rebuilt from `structInstances` order. |
| `constructorCodeIndex` | S | Static fallback semantics. |
| `staticParent` | S graph ref | Static inheritance chain. |
| `x`, `y`, `xprevious`, `yprevious`, `xstart`, `ystart` | S | Exact floats. |
| `persistent`, `solid`, `active`, `destroyed`, `visible`, `createEventFired`, `outsideRoom`, `spatialGridDirty`, `mouseOver` | S/D | Flags serialize, but `spatialGridDirty` and cell occupancy are rebuilt; inconsistent destroyed-at-boundary states fail quiescence validation. |
| `activeAlarmMask` | S validate | Must match alarm array. |
| `cleanupEventFired` | S | Lifecycle semantics. |
| `maskIndex` | S | Collision mask override. |
| `collisionCells` | D | Rebuilt by spatial grid. |
| `lastCollisionQueryId` | D | Rebased with `collisionQueryCounter`. |
| `selfVars` | S | Sparse varID -> RValue graph. Preserve exact varIDs including dynamic IDs. |
| `spriteIndex`, `imageSpeed`, `imageIndex`, `imageXscale`, `imageYscale`, `imageAlpha`, `imageAngle`, `imageBlend` | S | Visual instance state. |
| `depth`, `layer` | S | Ordering/layer membership. Validate against runtime layer instance elements. |
| `speed`, `direction`, `hspeed`, `vspeed`, `friction`, `gravity`, `gravityDirection` | S | Motion state exactly, including redundant-vector consistency quirks. |
| `physicsBody` | A | Must be null/inactive in VS lane. |
| `physicsContact` | S | Scalar contact cache even if physics unused. |
| `pathIndex`, `pathPosition`, `pathPositionPrevious`, `pathSpeed`, `pathScale`, `pathOrientation`, `pathEndAction`, `pathXStart`, `pathYStart` | S | Path following state. |
| `alarm[12]` | S | Exact alarms. |
| `timelineIndex`, `timelinePosition`, `timelineSpeed`, `timelineLoop`, `timelineRunning` | S | Timeline state. |

`Instance_copyFields` is useful evidence but not sufficient as a restore mechanism: it intentionally omits identity/lifecycle fields and shares arrays through normal copy semantics. Snapshot restore needs identity-preserving graph reconstruction.

### 4.10 VM substate inventory

Although not Runner fields, these are mandatory:

| Exact state | Verdict | Notes |
|---|---|---|
| `vmContext->globalScopeInstance` | S graph | All global variables live in its `selfVars`. |
| `vmContext->staticInitialized` | S | One bool per code entry for WAD17. |
| `vmContext->staticStructs` | S graph mapping | Code index -> static struct identity. Must not be dropped by blind `VM_reset`. |
| `vmContext->actionRelativeFlag` | S | D&D compatibility state. |
| `vmContext->nextDynamicVarID` and dynamic `varNameMap` entries | S/D | Names from data.win are immutable; dynamically allocated varIDs must persist or later struct field access can diverge. |
| `vmContext->currentArrayOwner` | S | **Amended 2026-12-06 (P1 review #6, ruling R6): serialized as a 9-byte null\|u64 token in INST.** Originally A/X ("assert null at boundary"), but vm.c sets it only in VM_create/VM_reset (:3529) and on every BREAK_SETOWNER (:2683), NEVER clearing at script exit/frame end — it is non-null on every real donor frame (f996: 18 arrays carry u64 tokens), so asserting null would hard-fail every capture. Serializing eliminates the risk if a script writes an array before BREAK_SETOWNER after restore. Array owner tokens themselves are also serialized on arrays. |
| `vmContext->savearefBalance` | A | Must be zero at boundary. |
| `ip`, `currentCallFrame`, `envStack`, exception state, VM stack | A | Must be empty/quiescent. P1b does not serialize continuation frames. |
| builtin/code lookup maps, `funcCallCache`, bytecode patching, cross references | D | Rebuilt from data.win/process. |
| profiler/tracing state | X/C | Tooling state, not sim. |

A critical implementation-design constraint: `VM_reset` frees/reallocates the static tables but does not itself preserve the static object graph. Snapshot restore therefore cannot use unmodified `Runner_reset`/`VM_reset` as its install path. It needs an explicit semantic teardown/install path that transfers the deserialized static mapping and global scope object graph without firing events or losing registry refs.

### 4.11 Runtime layer/tile inventory

`RuntimeView`, `GMLCamera`, `RuntimeBackground`, `TileLayerState`, `RuntimeBackgroundElement`, `RuntimeSpriteElement`, `RuntimeLayerElement`, and `RuntimeLayer` are serialized field-for-field with these ownership rules:

- `RuntimeLayerElement.backgroundElement` and `spriteElement` are owned payloads.
- `tileElement` may be borrowed from parsed room legacy tiles or owned after `layer_tile_create`; encode ownership and full tile data when owned. For borrowed tiles, encode room/layer/element identity and validate on rebind.
- `tilemapData` is the dangerous one: it is borrowed `RoomLayerTilesData` (`backgroundIndex`, `tilesX`, `tilesY`, flat row-major `tileData`) but is mutable through tilemap APIs. Do not serialize the pointer. Encode parsed-room/layer identity **plus** a full copy of current dimensions and tile data. Restore reloads the room payload if needed and copies the serialized tile bytes into the live mutable tilemap storage.
- `instanceId` remains numeric and is validated against restored instance identity.
- `dynamicName` is an owned string; parsed names are resolved through room data where available.
- `beginScript`, `endScript`, `shaderIndex`, draw order, offsets, speeds, visibility, alpha/blend, and element order are all semantic.

Persistent `SavedRoomState` requires the same treatment for inactive rooms. A mutation in a persistent room must survive even when that room is not current and even when lazy room payloads would otherwise be unloaded.

## 5. Derived caches and teardown/reconstruction

The hard rule: never resurrect a stale cache just because it was memory-adjacent. Rebuild caches from semantic state, then validate invariants.

Rebuild list:

1. `instancesByObject` and `instancesByExactObject` from exact instance order/object inheritance.
2. `instancesById` across live instances, saved persistent-room instances, and structs in the same ownership regime as the original runtime.
3. `spatialGrid`: create for current room dimensions, insert live instances, rebuild `collisionCells`; reset/rebase `lastCollisionQueryId` and `collisionQueryCounter` together.
4. `cachedDrawables`: empty, `drawableListStructureDirty=true`, `drawableListSortDirty=true`.
5. runtime layer instance-element links validated against `instance.layer`/membership; mismatches are decode/semantic corruption.
6. event tables/assets maps already built at Runner creation are untouched.
7. camera matrices can be serialized for exactness, but simple follow-camera matrices are validated/recomputed where the engine already does so.
8. mouse room coordinate cache recompute after view/camera restore.
9. audio backend realization, surface native objects, texture objects, shader GL objects, vertex batching state.

Teardown list must respect the ordering lesson in `cleanupState`: physics first; VM references before instance memory; instances; saved rooms; particles/emitters; ds pools before struct bulk-free; call-later callbacks; structs; maps/layers; mp grids; async; INI; files/file-find; spatial grid. It also must repair two lifecycle gaps before use as a general snapshot teardown:

- `gmlBufferPool` is not freed by current `cleanupState`/`Runner_free`; snapshot teardown cannot copy that leak into a repeat-restore path.
- blind `VM_reset` destroys static-table provenance. Static structs must be accounted for in the object graph before teardown and reinstalled afterward.

Restore does **not** call `initRoom` and does **not** fire Create/Room Start/Room End events. It installs the already-existing room state directly. Persistent-room save/restore functions are prior art for ownership transfer, not semantics to reuse verbatim.

## 6. Surfaces and rendering

Void Stranger uses surfaces heavily. Pixel state is therefore sim state, not presentation cache.

### 6.1 Surface schema

For the GL surface table serialize:

- exact slot count and slot positions, including zero tombstones left by freed surfaces;
- width/height for each live slot;
- top-down RGBA8 color pixels exactly as returned by `surfaceGetPixels`;
- whether the slot is the application surface;
- logical surface id and references from views/layers/instances.

Native FBO/texture/depth handles are never serialized. Restore recreates slots at the same numeric ids, preserving tombstones because ids are monotonically increasing append-only indexes in the GL backend. Then it uploads pixels through `GLCommon_surfaceSetPixels` ONLY — never `surfaceUploadPixels`, which skips the Y-flip/batch-flush/binding-restore (verified gl_common.c:417-454, Neon r1 #8.6) — and validates dimensions. Capture asserts `dataWin->sprt.count == gl->originalSpriteCount` (and tpag/txtr unchanged) so dynamic sprite creation cannot silently corrupt restore (Neon r1 #16.2).

*(Amended 2026-12-14, controller ruling post Phase-3 review: the "uploads pixels through `GLCommon_surfaceSetPixels` ONLY" phrasing is superseded — pixel upload happens INSIDE the backend `installSurfaceTable` implementation through a shared Y-flip-correct helper extracted from `GLCommon_surfaceSetPixels`, after each new FBO passes framebuffer-status validation and BEFORE the old table is destroyed. `GLCommon_surfaceSetPixels` is the wrong vehicle at install time because it targets the live table and cannot participate in the atomic swap. The never-`surfaceUploadPixels` constraint stands unchanged. Capture-side count assertions extended: exact texture/sprite/tpag/txtr/font count invariants enforced via a `validateStaticAssetCounts` vtable hook plus `originalFontCount` recorded in data_win.)*

Depth-buffer content is initially excluded as non-color implementation state, because GML surface semantics in this game are color-surface semantics and depth is cleared/rebuilt by draw passes. This is a spike question: if any donor shader/3D path can observe stale depth across a frame boundary, color-only restore is insufficient. Current scan gives no 3D evidence.

### 6.2 Renderer state

Serialize renderer-base mutable state:

`drawColor`, `drawAlpha`, `drawFont`, `drawHalign`, `drawValign`, `circlePrecision`, `gmlMatrices[5]`, `currentShader`, `texFilter`, `blendFactors`, `cameraCurrent`, `drawDepth`, `legacyTextureCoordinates`.

*(Amended 2026-12-14, controller ruling post Phase-3 review: `blendFactors` is a dead field engine-wide (zero readers/writers) and is dropped from the serialized list; blend state is instead serialized as the canonical GML `bm_*` representation (mode, src/dst factors, alpha, equation) — the engine internally canonicalizes on GML units, converting to GLenums only at `glBlendFunc` call sites. Reference-semantics ruling: `gpu_set_blendmode_ext` NEVER touches the blend equation (reference GameMaker exposes `gpu_set_blendequation` separately; YoYo bug #5496; donor `obj_dancing` Draw event relies on persistent-equation behavior), so the equation is serialized as independent persistent GPU state, not derived from the ext factors.)*

Treat `previousViewMatrix`, `CPortX/Y/W/H`, batch state, current primitive state, host framebuffer binding, and texture objects as frame/transient derived state. Rebuild at next frame.

Serialize/reapply backend-independent GPU state where it is GML-visible and survives outside a single draw call: blend enable/mode/factors, color-write masks, alpha-test enable/ref, fog enable/color/range, depth test/write/cull if reachable. `d3d` state is unsupported unless proven used; no donor evidence currently justifies a full 3D-state serializer. A non-null/nontrivial state must hard-fail rather than reset silently.

Shaders are asset programs: native shader compilation is rederived. Uniform values are not globally persistent in this engine unless stored elsewhere; scan-driven corpus must prove shader visuals by pixel comparison. Surface-backed texture handles must resolve to restored surface ids.

### 6.3 Headless/windowed split

The strict oracle remains headless with real render/pixel capture: headless mode already keeps rendering active in a hidden window with the normal renderer (verified loop.c:1666; NOOP is a separate compile-time renderer rejected under BACKEND=sdl2). Audio under plain --headless is NoopAudioSystem, which makes audio digests vacuous; the semantic audio oracle therefore requires a hermetic miniaudio null-device mode (real MaAudioSystem + parseAudo, no host device) — see §7 amendment. Semantic surface restore must be backend-capable in both modes. Do not repeat the P1a physical-mixer boundary by accident. *(Amended 2026-12-04 per Neon review #3.1/#4.1.)*

## 7. Audio reconstruction

P1a already established the correct boundary: `ma_sound`, `ma_decoder`, device streams, mixer voice slots, and backend nodes are never serialized. The authoritative state is semantic voice state.

Serialize in `AUDI`:

- one `AudioTrackPosition` per live semantic voice: `instanceId`, `soundIndex`, `positionSeconds`, `playing`, `looping`, `gain`, `pitch`, `fadeStartGain`, `fadeTargetGain`, `fadeTimeRemainingSeconds`, `fadeTotalTimeSeconds`;
- voice ordering and backend `nextInstanceCounter` (or validation-equivalent counter capability) so future ids cannot collide or diverge;
- listener position and listener-group gains;
- audio group gain tuples (`current`, `start`, `target`, `timeRemaining`, `totalTime`);
- `requestedMasterGain`;
- `lastMusicInstance`;
- emitter state if implemented/present;
- stream table only as hard-unsupported initially (no donor evidence).
- **loaded-audio-group mask** (`audioGroups` loaded state): Void Stranger loads audiogroup_music/audiogroup_soundeffects in obj_game_Create_0; `maPlaySound` indexes `audioGroups[sound->audioGroup]` without a bounds check (verified ma_audio_system.c:358), so restore must prevalidate/load required groups during decode-before-commit, serialize the loaded mask, and add the bounds check. `fmodSystem` must be asserted null (unsupported backend). *(Added 2026-12-04 per Neon review #4.2.)*

At capture in a live interactive lane, enumerate backend voices into this semantic table. In playback/fast-forward lanes the virtual table is already authoritative, but P1b should canonicalize to the same schema. Capture must happen after the backend update for the frame so positions/fades match the uninterrupted boundary.

Restore:

1. suspend/stop every physical voice before memory commit;
2. install semantic state;
3. recreate voices through explicit-id realization (`playSoundWithInstanceId` prior art);
4. seek to `positionSeconds`;
5. apply current gain immediately and continue active linear fade only for remaining time (`AudioTrackPosition_applyHandbackGain` semantics);
6. apply pitch and paused state;
7. reconcile `nextInstanceCounter` with realized ids;
8. restore group/listener/master state;
9. resume backend.

Semantic audio state is mandatory-exact (§15 D4, owner 2026-12-04): voice identity, position, gain, pitch, remaining fade, and paused flag must all restore; a realization failure after prevalidation fails the restore into the explicit D8 fallback — best-effort silence is NOT an acceptable interactive posture. Gapless physical continuation remains explicitly best-effort, not bit-exact mixer fidelity: the capture boundary is frame-granular while the mixer renders continuously; decode/resampling phase and fractional output-buffer phase cannot be serialized semantically. Seek granularity, crossfade, and one-output-buffer discontinuity are acceptable interactive residuals if the strict sim oracle passes. The oracle does not claim physical mixer bit fidelity.

## 8. Instant in-process restore architecture

### 8.1 Ownership split

Keep the Python `SlotStore`/session layer as authority for:

- slot selection, branch lineage, tip preservation, `tip_history`, union-ledger metadata;
- immutable content-addressed object storage and manifest validation;
- atomic sandbox staging/exchange;
- lineage forging/policy application;
- crash-safe control-plane ownership.

Move memory authority into the engine:

- semantic capture at the exact boundary;
- semantic artifact validation/decode;
- in-process teardown/install;
- renderer/audio/time/input realization.

This preserves the existing safety model while deleting process relaunch and fast-forward replay from the normal path.

### 8.2 Quicksave protocol

1. At the post-full-frame boundary the engine validates quiescence.
2. It serializes memory to a temporary `VSSNAP1` object and writes it atomically, or streams it to the controller through the state directory. Direct engine write plus controller validation is preferred to avoid a huge control-plane copy.
3. The controller validates hash/manifest/chunk digests, captures the sandbox tree, records input/time provenance segments, and commits one immutable slot record.
4. Only then does it write `response.ok`. If validation fails, restore/capture must fail loudly; no partial slot is visible.

Quicksave remains synchronous at the boundary. Target cost is dominated by surface readback and graph encoding, not session length.

### 8.3 Quickload/rewind protocol

1. Controller selects the immutable slot and archives the live tip before mutation, as P1a already does.
2. Controller stages the target sandbox tree in a sibling generation directory. It does not mutate the live tree in place.
3. Controller sends a restore plan correlated to the engine request: slot id, semantic object id/path, sandbox generation id, meta-visibility mode, lineage policy hash.
4. Engine parses and fully validates the `VSSNAP1` object into a detached representation before touching live state. Decode is transactional: malformed graph, unsupported active feature, missing asset identity, bad reference, or surface payload corruption means no mutation.
5. Controller atomically exchanges sandbox directories and acks. During TEARDOWN (before installing the snapshot's FILE chunk), the engine invalidates pre-restore external file state (`currentIni`, `currentIniDirty`, `cachedIni`, open file handles/file-find state) — P1a's `Runner_invalidateExternalFileState()` destroys dirty INI state and must NOT run after install; the snapshot's FILE chunk then installs the checkpoint's INI state (Neon r1 #13, verified restore_file_state.c).
6. Engine suspends audio/input, tears down old semantic state in the explicit order of §5, installs the detached graph, rebuilds caches, uploads surfaces, realizes audio, rebases time, reapplies input/window/cursor state, and resumes at the next normal frame boundary.
7. No Create, Room Start, Room End, or other events fire. No process relaunch occurs.

The control pause remains outside game time via the existing meta-pause/time-rebase policy. Unlike P1a, the expected pause is artifact validation + memory install. Latency calibration (§15 D3, owner 2026-12-04): 100 ms is "very good", 2 s is "sluggish but not a total letdown". Derived budget (AGENT-DEFAULT, confirm at spike): ≤100 ms stretch, ≤250 ms design target for ordinary states, hard 2 s acceptability ceiling — a restore above 2 s fails the product bar. Hard budget spike-measured.

### 8.4 Failure containment

Decode-before-commit is mandatory. The dangerous window starts only after teardown. Therefore validation must front-load every fallible check that can be front-loaded: schema, references, unsupported state, asset/data.win identity, surface payload dimensions/hashes, audio source existence/decoder validation, room payload availability.

After teardown, failures are treated as engine-fatal invariant violations, not silent partial restores. Accepted fallback policy (§15 D8, owner 2026-12-04): if an unavoidable late backend failure occurs, emit an explicit user-visible restore-degraded notice, write a machine-readable failure report plus state dump under `state-dir/failures/<stamp>/`, then terminate into the legacy P1a replay restore lane using the same immutable slot rather than continuing with corrupted memory. Silence is forbidden: the report exists so the owner can hand the failure back for debugging. This is not the normal product path.

## 9. Replay machinery and hybrid tails

Semantic snapshots are authoritative for exact checkpoints. A correctly captured quicksave needs no replay tail.

Replay remains necessary for:

- provenance and branch reconstruction;
- migration of P1a slots;
- independent oracle lanes;
- fallback when semantic capture hits an unsupported feature;
- crash recovery before the first semantic checkpoint.

The dense-replay cliff has two parts:

1. **Restore time/memory O(session)** — removed as the normal path by direct semantic restore.
2. **Recording memory O(session)** — not automatically removed, because v2 recorders currently accumulate frames in memory.

P1b therefore introduces segmented recording as a required hardening item: input/time logs are written as immutable frame segments at snapshot boundaries, with live memory bounded to the current segment. Branch metadata links segments. This is not a semantic requirement for restore; it is the memory-cliff fix.

Optional periodic background checkpoints (for example every N seconds) can bound fallback replay tails and improve crash recovery, but they cost surface readback and object-graph encoding. Do not enable them until measured. The dedicated autosave slot (§15 D2/D7) is the ratified home for this; user snapshot slots are already exact.

Hybrid tail policy:

- v2 slot = semantic snapshot at frame N + sandbox snapshot + branch/input-time segment links.
- legacy v1/P1a slot = boot artifact + full dense replay prefix + sandbox snapshot.
- optional recovered/migrated slot = semantic snapshot synthesized once at the terminal boundary of a legacy replay, then immutable thereafter.
- replay tail after a semantic snapshot is required only when restoring a frame for which no semantic snapshot exists. The user snapshot button (§15 D7) creates one at that exact frame, so ordinary load/rewind has zero tail.

## 10. Meta-visibility: `invisible` only

Owner decision 2026-12-04 (§15 D6): `authentic` mode is dropped from P1b scope;
`invisible` is the only mode. This amends master Q-A (toggle → invisible only).

P1a's `lineage.py` contains the correct data model for the invisible forgery.
The donor evidence matrix is exact:

- counter/evidence cells: `(4,2)`, `(4,3)`, `(5,2)`, `(5,3)`, `(6,3)`, `(6,1)`, `(8,0)`, `(8,1)`, `(9,0)`, `(9,1)`, `(10,0)`, `(10,1)`;
- continuous-time cells: `(2,0)`, `(2,1)`, `(2,2)`, `(2,3)`, `(9,2)`, `(9,3)`;
- all are inside the `Player Info` 23x4 ds_grid serialized into `save.vs`.

The file tree and memory graph are restored exactly to the checkpoint, and
logical time resumes continuously from the checkpoint time base. No lineage
cells are overlaid. This is a coherent forgery: memory, files, counters,
timestamps, and time sources agree. The demon court stays quiet because there
is no donor-visible contradiction.

Because P1b has no boot, the invisible forgery must hold in BOTH stores
directly: the semantic snapshot already restores the checkpoint's memory grid
and the sandbox exchange restores the checkpoint's `save.vs`, so both agree by
construction — no patcher is needed. The anti-forgery boundary still binds the
meta layer: it must not invent progress, write hidden markers into donor files,
or leave any donor-visible file/time contradiction.

Dropped (was §10.2): the authentic dual-store lineage overlay. Not implemented;
see §15 D6 for the decision history.

## 11. Oracle and evidence plan

The strict correctness contract does not weaken: snapshot -> restore -> continue must produce byte-identical canonical state dumps, pixels, and sandbox artifacts versus an uninterrupted lane under the same controlled input/time continuation.

### 11.1 Corpus extension

The existing 13 entries remain the corpus spine: boot/title, movement, dialogue, battle, demon court, post-death limbo, mode transition, real-time wait, mouse, gamepad, file-mutating event, two-generation, held-key release. Each gains at least two lanes:

1. legacy replay restore lane (kept while P1a fallback exists);
2. semantic in-process restore lane.

The same goldens should bind both lanes in `invisible` mode. Lane metadata may differ in manifests, but canonical capture/endpoint state, pixels, and sandbox bytes must not. A semantic lane that needs normalization the replay lane does not need is evidence of a serializer gap, not a reason to weaken comparison.

### 11.2 New assertions

The existing endpoint JSON does not cover every newly serialized channel. Extend oracle capture with canonical digests for:

- object-graph identity: shared array/method/struct references and cycles;
- `staticInitialized` plus constructor static values;
- ds pool tombstone positions and exact cell contents;
- buffer bytes/positions;
- mp-grid cells;
- RNG state;
- INI in-memory current/cached state and dirty flag;
- surface slot map and color-pixel hashes;
- semantic audio voice table/counters/gains;
- runtime layer order/tilemap contents;
- persistent-room saved states;
- input keyboard/mouse/gamepad persistent state.

These are oracle digests, not relaxation of the raw state dump. Where existing dumps already expose cells, exact comparisons remain.

### 11.3 Tamper controls

Add deliberate artifact or live-state mutation tests that must fail:

- one byte in a shared array element;
- array owner token or identity split (two references becoming copies);
- method bound instance id;
- static struct field/staticInitialized bit;
- ds_grid `ds_player_info` lineage cell;
- RNG lane/index;
- instance ordering or layer draw order;
- tilemap cell in a persistent inactive room;
- INI dirty in-memory-only cell;
- surface pixel byte and surface tombstone position;
- semantic audio instance id/cursor/fade remaining time;
- sandbox byte mismatch after restore;
- lineage cell mutation while `invisible` (must fail: invisible restores checkpoint-exact, no overlay).

The comparator must also prove it catches absence of a surface or voice, not only changed bytes.

### 11.4 Claims boundary

The clean strict oracle proves semantic state and rendered output under controlled virtual continuation. It does not prove physical mixer bit fidelity, human-perceived seamlessness, or arbitrary wall-clock future equality. Those remain separate interactive evidence lanes.

## 12. Spike questions ranked by risk

| Rank | Spike | Investigation approach | Timebox |
|---:|---|---|---:|
| 1 | Can the identity-preserving RValue graph round-trip arrays, structs, methods, static structs, globals, sharing, and cycles exactly? | Build a serializer vertical slice and C round-trip harness outside the runner first; include hand-built cyclic/shared graphs and donor mid-game state. | 3 d |
| 2 | Can teardown/install run repeatedly without leaks, dangling refs, static-table loss, or cache divergence? | Instrument allocations/refcounts; implement explicit semantic teardown design on paper then vertical-slice install/restore 10k iterations in a test harness. | 3 d |
| 3 | Are surface ids/tombstones/pixels and tilemap contents sufficient for pixel/state exactness? | Prototype capture/upload in hidden GL; corpus entries with heavy surfaces; compare color bytes and downstream pixels. Include depth-buffer question. | 2 d |
| 4 | Can backend semantic audio capture expose every needed counter/state, especially `nextInstanceCounter`? | Audit miniaudio backend; add capability inventory; test voices, fades, pause, loop, validation-failure ids. | 2 d |
| 5 | What exact fps/fps_real/date/time values are observable across the first post-restore frames? | Instrument builtins before/after restore in deterministic continuation; decide rebase/serialize semantics. | 1 d |
| 6 | How are borrowed mutable `RoomLayerTilesData` owned across current, persistent inactive, and lazy-unloaded rooms? | Trace tilemap mutation APIs and payload unload; design copy-back identity rules with one persistent-room fixture. | 1 d |
| 7 | Can in-process file exchange remain atomic and crash-safe when the same process keeps running? | Exercise controller staged exchange + engine invalidation; test crash before/after ack; confirm no hidden cwd/handle pinning. | 1 d |
| 8 | Is decode-before-commit sufficient to make late restore failure practically impossible? | Fault-inject surface allocation, decoder initialization, room payload load, memory allocation; classify prevalidatable vs residual. | 1 d |
| 9 | Builtin method reverse identity and array owner tokens: are there ambiguous/donor-visible edge cases? | Inventory method creation sites/owner values in real dumps; hard-fail cases explicitly. | 0.5 d |
| 10 | Artifact size/capture latency/memory overhead | Measure representative corpus states before optimizing; set compression and cadence budgets. | 0.5 d |

## 13. Phasing within P1b

### Phase 0 — spike gates (days 0-4)

Complete ranks 1-3 enough to de-risk the architecture. Gate: hand-built graph round-trip and one real donor state can serialize/deserialize in a test harness; surface capture/upload proof exists.

### Phase 1 — serializer core + inventory (days 3-8)

Implement container, strict validation, object graph encoder, instances/global/static state, ds/buffer/mp-grid pools, input/RNG/time logical state, runtime layers/basic tile state, INI state. No restore integration yet. Oracle: standalone round-trip digests.

### Phase 2 — in-process semantic install (days 8-12)

Implement explicit teardown/install, cache rebuilds, room/persistent-room state, control-plane v2 (named-slot select/load/snapshot model, §15 D7), logical-time rebase (virtualTime*/gameStartTime/metaPauseRealtimeNanos — moved from Phase 3: byte-state continuation diverges without it), surface slot-table STRUCTURE (slots/tombstones/dimensions/applicationSurfaceId, no pixel readback yet — moved from Phase 3: surface_exists/surface_create ids are sim-visible), held-input neutralization (§4.3), paused-boundary plumbing for both pause kinds (§15 D1), cold-start semantic boot, and the D8 failure-report handoff. Initial vertical slice may run headless and may omit surface PIXELS and audio realization. Gate: at least boot/title, movement, file-mutating entries pass byte-state continuation without process relaunch (in-process oracle protocol: dirty-then-restore, post-full-frame boundary dumps). *(Amended 2026-12-04 per Neon review #3/#5/#7/#9; master plan rev2.)*

### Phase 3 — surfaces/rendering/time hardening (days 12-15)

Add surface pixel readback/upload (GLCommon_surfaceSetPixels — Y-flip correct; never surfaceUploadPixels), renderer state, tilemap copy-back, fps/fpsReal measurement-window validation. Headless already runs a hidden window with the real GL renderer (loop.c:1666, sdl2.c SDL_WINDOW_HIDDEN) — no new hidden-GL infrastructure is needed. Gate: pixel-identical corpus subset and surface tamper tests. *(Amended 2026-12-04 per Neon review #3/#8.)*

*(Re-baselined 2026-12-14, controller ruling post Phase-3 plan review: the hardened scope — cross-layer schema/Python parity task, atomic install-with-pixels, RNDR chunk, tilemap copy-on-write oracle, pixel-oracle activation plus tamper suite — is estimated at ~10.5 person-days serial single-implementer plus per-task contrarian review cycles, superseding the 4-day window. Per-task estimates live in the Phase-3 implementation plan; Phase 4 audio implementation does not start until M3.)*

### Phase 4 — audio + segmented recording/control UX (days 15-18)

Add semantic backend capture/realize, counter reconciliation, group/listener/master state, segmented input/time logs, restore latency measurement, fallback behavior. Gate: interactive smoke and state corpus audio digests; dense memory cliff demonstrably bounded.

### Phase 5 — GUI + full corpus hardening (days 18-21)

Implement the save-state GUI (§15 D9: slot list, select/load/snapshot, controller navigation), full 13-entry semantic lane, two-generation/rewind stress, crash/failure hardening with explicit failure reports (§15 D8), migration utility/documentation. Gate: strict corpus green, GUI interactive smoke, and owner playtest build.

These phases overlap deliberately; the serializer core and spike work should not wait for perfect audio policy.

## 14. Migration, rollback, and artifact policy

P1a artifacts are not convertible byte-for-byte into memory snapshots because they contain no memory image. Honest non-migration is acceptable: legacy slots remain restorable through the replay lane as long as that lane ships.

A migration utility may replay a legacy slot once, reach its exact terminal boundary, capture a `VSSNAP1`, and write a new v2 slot. That is a new artifact derived from the legacy lane, not a reinterpretation of the old one. Metadata must record `migrated_from_slot_id`, replay validation status, and whether physical audio realization was best-effort.

Rollback strategy:

- Keep the P1a replay lane compiled and tested throughout migration and testing (§15 D5, owner 2026-12-04); retirement after that window requires an explicit owner decision.
- Semantic lane is opt-in per engine/schema version until the full corpus is green; a single launch flag or slot-record capability bit selects fallback.
- If semantic restore validation fails before commit, report error and leave live state untouched. If product settings allow, offer explicit legacy replay fallback rather than silently choosing it.
- Artifact schemas coexist by chunk/version, never by mutating old immutable slot records.

Disk policy: snapshots are immutable compressed objects. Surface pixels dominate. Measure before choosing a byte cap (none ratified). Slot budget is ratified (§15 D7, 2026-12-04): one dedicated autosave slot plus three user slots; the autosave slot is overwritten in place by its cadence, user slots are written by the snapshot button into the selected slot. Rewind chains share unchanged sandbox objects through content addressing; memory objects are deduplicated only at whole-object level unless chunk-level storage is introduced later.

## 15. Owner decision ledger (answers recorded 2026-12-04)

Verbatim owner answers from the 2026-12-04 review chat. Provenance labels:
**OWNER-RESOLVED** = explicit owner statement (product choice ratified);
**AGENT-DEFAULT** = engineering derivation standing unless overruled;
**PROPOSED** = awaiting the owner's word. Mechanism derivations are flagged
separately from the ratified product choices so they can be corrected without
re-opening the decision itself.

### D1 — Paused quicksave · OWNER-RESOLVED (product)

> "In theory, we should be able to take a 'shot' of the game even if paused."

Paused capture is supported; the reject/defer interim rule is overruled.
Scope (Neon r2 #5, verified): BOTH pause kinds — Void Stranger's in-game
pause (`obj_pause` / `global.pause == true`, runner keeps stepping) AND
engine pause (`runner->paused == true`, F8 under legacy debug keys only,
loop.c:2024). Capture at the inter-frame quiescent boundary (§2) with the
pause state serialized; restore resumes in the same pause kind. No mid-step
boundary is invented. The paused parity corpus lane tests both kinds.
Loop plumbing (`wasPaused` reconciliation, paused test-control trigger,
frame_count==0 policy) is Phase 2; per-voice GML-pause vs engine-pause
preservation is Phase 4 with the audio backend (Neon r2 #6).

### D2 — Automatic checkpoints · OWNER-RESOLVED (structure)

> "enable user snapshots, and have another slot dedicated to 'auto save'."

One dedicated autosave slot alongside the user slots (budget in D7).
Cadence — OWNER-RATIFIED 2026-12-04 ("Yes ratified"): autosave on room
transition and every 60 s of stepped play, whichever comes first; the single
autosave named-slot pointer is repointed to a new immutable checkpoint
(pointer model, §14/plan Key Interfaces — never mutates an old record).

Failure semantics — OWNER-RESOLVED 2026-12-16 ("implement bounded retry",
integration-review finding): cadence measures successful commits, not bare
attempts. When a triggered automatic autosave fails to durably commit —
capture never started, staged publication failed, or the controller rejected
the artifact — the trigger is NOT satisfied: the autosave re-arms and retries
at a quiescent post-frame boundary after 5 s of stepped play, up to 3 retry
attempts per trigger. A natural trigger during a pending retry starts a
fresh trigger with a full retry budget. Exhaustion abandons that trigger:
the cadence then continues naturally from the next room transition or 60 s
accumulation, and the abandonment is logged as an explicit diagnostic — a
skipped autosave is never silent. Restore/load commits reset retry state
together with the cadence state. This bounded retry applies only to the
automatic autosave; user-initiated and test-control captures keep their own
existing one-shot/retry-blocked contracts.

Cadence-clock interpretation — CONTROLLER-RESOLVED 2026-12-16 (pending owner
ratification at closeout; required because the literal first text was
self-contradictory, as the task-6 review proved): "cadence measures
successful commits" means the 60 s accumulator resets exactly at a
successful autosave commit, at a restore/load commit, and at abandonment of
an exhausted trigger — NEVER at bare trigger detection. The accumulator is
not reset when a trigger fires, so the next autosave is due 60 s of stepped
play after the last durable commit regardless of how many failed attempts
intervened. While a retry is pending the 60 s branch is suppressed (an
unreset accumulator would otherwise re-fire every frame and refill the
budget infinitely); consequently the "60 s clock during a pending retry"
case cannot occur and is vacuous by design — the natural refill during a
pending retry is the room-transition case only. After abandonment the
accumulator restarts from zero, giving a quiet accumulation period rather
than an immediate re-trigger storm. An automatic autosave superseded by a
committing restore in the same drain is logged explicitly; "never silent"
admits no exceptions.

### D3 — Restore latency · OWNER-RESOLVED (calibration, no hard number)

> "2 seconds is already slugish, but not a let down totaly, while 100 ms is very good"

Budget — OWNER-RATIFIED 2026-12-04 ("Yes ratified"): ≤100 ms stretch goal,
≤250 ms design target for ordinary states (spike-measured, §8.3, with real
surface readback and real audio decode — headless-noop measurements are
invalid), 2 s outer acceptability ceiling for worst-case large-surface
states; a restore above 2 s is a product failure.

### D4 — Audio failure posture · OWNER-RESOLVED

> "exact-state means even audio should be restored"

Semantic audio state (voice identity, position, gain, pitch, remaining fade,
paused flag) is mandatory-exact. A realization failure after prevalidation
fails the restore and takes the explicit D8 fallback — never best-effort
silence. The §7 physical residual (fractional mixer/decode phase) is unchanged:
it is physically unserializable and stays an honest documented residual, not a
posture exemption.

### D5 — Legacy replay retention · OWNER-RESOLVED

> "during migration and testing"

The P1a replay lane ships throughout migration and testing. Retirement after
that window is an explicit owner decision, never automatic. Migration utility
per §14.

### D6 — Authentic mode · OWNER-RESOLVED 2026-12-04: DROPPED

> "no, I don't want it, let's drop it"

(Same-turn correction of an initial "yes I want it, opt in"; the correction
governs.) `authentic` meta-visibility is removed from P1b scope. The dual-store
lineage overlay (§10.2 as previously drafted) is NOT implemented; no authentic
corpus assertions; the memory/file lineage-divergence tamper control is removed.
`invisible` remains the only mode. This amends master Q-A (toggle → invisible
only) — amendment recorded in the master design 2026-12-04.

History (kept for provenance): the overlay rule was elaborated and proposed
2026-12-04 because P1b has no boot-time file→memory load; the owner then
clarified he expected snapshots to be undetected, which is exactly `invisible`
semantics, and chose to drop the detection mode rather than build it.

### D7 — Artifact retention · OWNER-RESOLVED (slot budget)

> "let's keep on single automatic slot (autosave) and let say... only 3 possible slots for user saves"

Budget: 1 autosave slot + 3 user slots. No byte cap was ratified, so the §14
measure-first disk policy stands.

Hotkey model — OWNER-RESOLVED 2026-12-04 (overrules the earlier agent ring
mapping): three distinct roles — one button SELECTS a slot, one button LOADS
the selected slot, one button SNAPSHOTS into the selected slot.

> "better: one button selects slot, one 'loads' that slot, one button snapshots."

Concrete mapping — OWNER-RATIFIED 2026-12-04 ("Yes ratified"): F9 = snapshot
into selected slot, F10 = load selected slot, F11 = cycle selection through
the 3 user slots + autosave. The selected slot is shown in the save-state GUI
(D9) so selection is never invisible. Autosave remains written by the D2
cadence, never by the snapshot button. The GUI exposes the same three
operations; hotkeys and GUI are two routes to one mechanism.

### D8 — Crash fallback visibility · OWNER-RESOLVED

> "must be explicit so we can immediately come back to you and report the failure. A failure report and dump would be helpful then"

In-process commit failure → explicit user-visible restore-degraded notice, a
machine-readable failure report, and a state dump, then the explicit legacy
replay fallback (§8.4). AGENT-DEFAULT report shape: JSON (slot id, failure
stage, violated invariant, engine/serializer versions, artifact hashes) plus a
dump bundle, written under `state-dir/failures/<stamp>/` so the owner can hand
it back for debugging.

### D9 — Save-state GUI · OWNER-RESOLVED 2026-12-04

> "the save slots and mechanisms must have GUI too, not just shortcuts"

The slot system (select / load / snapshot, slot occupancy/status, autosave
state) must be operable through an in-game GUI, not only hotkeys.

Trigger — OWNER-RESOLVED 2026-12-04 ("I'll go with the recommendation, base it
on conventions"), mechanism corrected per Neon r2 #2 (verified): keyboard
**F1** opens/closes the panel (RetroArch menu-key convention; unused by donor
GML; in the engine F1 IS a legacy debug-overlay key at loop.c:2219 under
`legacyDebugKeysEnabled` — the save-state lane overrides it exactly like
F10/F11: `saveStateFilterHotkeys` must intercept/consume VK_F1 incl.
lastKey/lastNonSaveStateKey reconstruction, and `filterSaveStateKeys` in
input_recording.c must filter it). Controller: **hold Back/Select + tap
Start** opens/closes. Back/Select (`gp_select`) has ZERO donor GML references
(verified); Start IS the donor pause/menu button (obj_menu_Step_0.gml:139),
so while Back/Select is held, Start press/down/release edges are suppressed
from runner->gamepads AND InputRecording, and release edges are drained on
GUI close — a same-frame two-button chord would leak Pause on human timing.
L3+R3 rejected: stick clicks are rebindable donor actions
(obj_menu_Step_0.gml:143-147). Inside the panel: d-pad/left stick navigate,
A/face1 = load selected, X/face3 = snapshot into selected, B/face2 = close.
All panel navigation is shielded from donor input (review #6.5).

AGENT-DEFAULT shape (standing unless overruled): a NEW meta-panel renderer
(the engine's debug_overlay.c is collision-mask drawing, not UI machinery —
verified), drawn as a host-chrome pass AFTER captureScreenshot(0) and BEFORE
swap so donor pixels stay clean; listing the 3 user slots + autosave with
capture frame/room/time metadata, highlight on the selected slot, and
select/load/snapshot actions; opening it uses a modal meta-pause so game time
and recordings do not advance while browsing, audio suspends, and the full
open duration is excluded from virtual time. The GUI is meta UI: it must not
perturb the vanilla sim (master anti-goal). Slot status reaches the panel via
`control/slots_status.json` (atomic write by SlotSession).

## 16. Acceptance criteria for P1b

P1b is done only when all are true:

- Slot load (and rewind via slot selection) restores in-process with no fast-forward replay and no process replacement in the normal path (§15 D7 select/load/snapshot model).
- Capture/restore cost is independent of total session length; recording memory is bounded by segmentation rather than the full session.
- Strict 13-entry corpus passes semantic lane for state, pixels, and sandbox, plus the extended serializer digests, plus a paused capture/restore parity lane (§15 D1).
- Surface and audio tamper controls fail when their state is mutated.
- `invisible` mode leaves no donor-visible file/time contradiction. `authentic` mode is dropped from scope (§15 D6, owner 2026-12-04); no lineage overlay is implemented.
- Semantic audio state restores exact (§15 D4); a realization failure takes the explicit notice + failure report + dump + replay fallback path (§15 D8), never silence.
- Restore latency meets the §15 D3 budget (≤250 ms ordinary design target, 2 s hard ceiling, spike-measured).
- Slot budget enforced: one autosave slot + three user slots (§15 D7).
- Save slots and mechanisms are operable through an in-game GUI — select, load, snapshot, slot status — with hotkeys as shortcuts, not the only route (§15 D9).
- Unannotated engine regression gate remains green.
- The residuals register states physical-mixer fidelity, held-hardware input epistemology, unsupported feature families, and any depth-buffer limitation honestly.

The central architectural commitment is therefore: **schema'd, identity-preserving semantic object graph; direct in-process install; externalized immutable file/artifact authority; replay retained as proof and fallback rather than correctness mechanism.**
