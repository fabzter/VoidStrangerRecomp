# Canonical Source Tree + Rebuild Verification Loop — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the canonical editable source tree of Void Stranger and prove the full round-trip: tree → rebuilt data.win → behaviorally identical gameplay on clean-room runtimes.

**Architecture:** A .NET console tool (`tools/vstool/`) referencing UndertaleModLib.dll + Underanalyzer.dll (local DLLs from `/Users/fabzter/tools/utmt-cli/` — not on NuGet) provides all data.win operations. A Python tree-builder assembles `tree/` from `decompiled/` artifacts. The rebuild is donor+patch: original data.win as base, tree content injected, GML recompiled via Underanalyzer. Verification is differential playback on the Butterscotch `+void_stranger` fork + gmrunner room sweep.

**Tech Stack:** .NET 10 C# (UndertaleModLib 0.9.2.0), Python 3 (tree builder), Bash harness scripts, Butterscotch/gmrunner (already built in spikes/).

**Spec:** `docs/superpowers/specs/2026-11-27-native-macos-recompile-design.md` (APPROVED). Evidence: `docs/spike-results.md`, `docs/enum-analysis.md`, `docs/decompilation-report.md`.

**Plan covers:** Phase 2 Milestone 0 (compile feasibility) + Phase 1 (canonical tree) + Phase 2 core (rebuild + differential loop). Phase 3 (.yyp/IDE) is a separate future plan.

## Global Constraints

- NEVER commit `original/`, `decompiled/`, `spikes/`, or `tree/` — copyrighted content, user decision 2026-11-27. `.gitignore` must cover `tree/`.
- Tooling (tools/, docs/, plans) IS committed; commit author fabzter.
- UndertaleModLib reference: `/Users/fabzter/tools/utmt-cli/UndertaleModLib.dll` + `Underanalyzer.dll` via `<Reference>` with HintPath — absolute path acceptable (machine-local tooling), documented in tools/README.
- UTMT CLI scripting gotchas apply (skill `gamemaker-datawin-decompile-pipeline` §3): fully-qualified types, `Convert.ToInt32` for enum casts, reflection-probe members before use.
- All GML recompilation must use Underanalyzer through UndertaleModLib's Compiler namespace (`CompileGroup`/`CodeImportGroup`), not the GUI.
- data.win is bytecode 17, GEN8 major=2023 minor=6, VM build. Donor: `original/data.win` sha256 verified against `original/SHA256SUMS.txt` before every build.
- Bash tool policy: no cat/head/tail/grep/find — python3 heredocs OK.

## Review Focus

1. **A GML entry that compiles clean but changes semantics** (decompiler sugar → different codegen, e.g. `repeat`/`with` scoping or `UnknownEnum` member injection) — differential playback catches this; Task 2's verdict criteria must not be "compiles" but "playback-identical".
2. **Sprite frame targetX/Y compositing** — extraction PNGs are untrimmed source crops; the tree must carry TPAG target offsets or rebuilt sprites shift position. Task 4 tests composite correctness against metadata.
3. **audiogroup membership** — music OGGs live in audiogroup1/2.dat; a rebuilt data.win that loses group assignment silently breaks streaming music. Task 5 must round-trip group IDs.
4. **`obj_begin` boot chain** — csv load + palette setup + `application_surface_draw_enable(false)`; any boot regression bricks everything downstream. The playback smoke test's first checkpoint is menu reachability.
5. **Asset index stability** — GML numeric refs (1921 spr-ish + 79 snd-ish) are positional indices into TXTR-independent resource arrays; insertions shift them. Task 6's rebuild must preserve exact original asset ordering (donor+patch helps; the test is count+order equality).

---

### Task 1: vstool scaffold + compile harness

**Files:**
- Create: `tools/vstool/vstool.csproj`
- Create: `tools/vstool/Program.cs`
- Create: `tools/vstool/CompileHarness.cs`
- Create: `tools/README.md`

**Interfaces:**
- Produces: `vstool compile-check <data.win> <outdir>` CLI command → writes `<outdir>/compile-report.json` with shape `{total, compiled, failed:[{entry, error}], strategy}`.
- Consumes: `original/data.win` (donor, read-only).

- [ ] **Step 1: Scaffold the project**

`vstool.csproj`: net10.0 console, `<Reference Include="UndertaleModLib"><HintPath>/Users/fabzter/tools/utmt-cli/UndertaleModLib.dll</HintPath></Reference>` + same for Underanalyzer.dll; copy-local true. `Program.cs` switches on args[0] with usage text. `tools/README.md` documents the dependency. Verify: `dotnet build tools/vstool` exit 0.

- [ ] **Step 2: Write the compile harness**

In `CompileHarness.cs`: load data.win via `UndertaleModLib.UndertaleIO` read path (reflection-probe exact API: `UndertaleModLib.UndertaleData` load methods — use the same call `UndertaleModCli` makes, visible in shipped `UndertaleModCli.dll` XML docs or by probing types). For each of the 10,269 code entries: decompile (UndertaleModLib Decompiler with game settings) → compile back via CompileGroup → record success/error. Probe member names first per global constraints (XML docs incomplete for nested types).

- [ ] **Step 3: Run on 50 entries first**

Run harness limited to first 50 code entries (add `--limit` flag). Verify: report JSON exists, compiles-or-fails per entry, errors are real compiler messages.

- [ ] **Step 4: Commit**

```bash
git add tools/ && git -c user.name=fabzter -c user.email=fabzter@users.noreply.github.com commit -m "vstool scaffold with compile harness"
```

### Task 2: Full-corpus compile feasibility verdict (MILESTONE 0)

**Files:**
- Create: `tools/vstool/RebuildCommand.cs` (minimal donor-load+save round trip)
- Create: `tools/tests/test_compile_feasibility.py`
- Create: `docs/compile-feasibility.md`

**Interfaces:**
- Consumes: `vstool compile-check` from Task 1.
- Produces: verdict doc consumed by Task 3 format decisions: `docs/compile-feasibility.md` stating strategy A (recompile-all viable) or B (bytecode fast-path needed) + the exact failure list.

- [ ] **Step 1: Full-corpus compile check**

Run `vstool compile-check original/data.win out/compile-full` (out/ gitignored) on all entries. Expected runtime: minutes-scale. Record pass/fail counts.

- [ ] **Step 2: Baseline donor round-trip**

Implement `vstool rebuild` minimal version: load donor data.win, recompile ALL code entries from their own decompilation (no edits), save as data.win'. This isolates compile correctness from tree-format concerns.

- [ ] **Step 3: Behavioral proof — Butterscotch input playback**

Replay the spike's existing input-playback suite (Butterscotch fork, artifacts in `spikes/butterscotch-vs/`) against BOTH donor-original and rebuilt data.win. Write `tools/tests/test_compile_feasibility.py` comparing: room-transition sequence, frame-count per room, zero-error completion. Expected FAIL criteria defined up front: any divergence in room sequence or any runtime error in rebuilt-only.

- [ ] **Step 4: Write the verdict**

`docs/compile-feasibility.md`: compile rate, behavioral diff result, per-failure analysis (which GML constructs break), strategy decision A/B. If compile rate < 99% or playback diverges: strategy B — entries that fail or diverge keep original bytecode unless edited; tree gains `gml/_provenance.json` marking compile-clean vs bytecode-pinned entries.

- [ ] **Step 5: Commit**

```bash
git add tools/ docs/compile-feasibility.md && git -c user.name=fabzter -c user.email=fabzter@users.noreply.github.com commit -m "Milestone 0: compile feasibility verdict"
```

### Task 3: Tree format spec + tree-builder scaffold

**Files:**
- Create: `docs/tree-format.md`
- Create: `tools/treebuilder/build.py`
- Create: `tools/tests/test_tree_layout.py`

**Interfaces:**
- Produces: canonical layout (decided here, used by Tasks 4-6):

```
tree/
  project.json          # asset order arrays, gen8 config, audiogroup assignments, texture groups
  gml/<entry>.gml       # one file per code entry, exact decompiled text
  gml/_provenance.json  # compile-clean vs bytecode-pinned (strategy B only)
  rooms/<name>.json     # full layer data incl. tiles, instances, creation code refs
  sprites/<name>/meta.json + frame-N.png (+ TPAG target offsets IN meta.json)
  sounds/<name>.{wav,ogg} + sounds/_groups.json
  tilesets/<name>.json+png  fonts/<name>.json+png  shaders/<name>/{vsh,fsh}.glsl
  strings/strings.json  textdb/voidstranger_data.csv + textdb/decoded.csv
  paths/  backgrounds/  extensions/steamworks.json
```

- [ ] **Step 1: Write the failing layout test**

`test_tree_layout.py`: asserts tree/ exists with all expected sections, counts match ground truth (1196 objects' events as gml files + 246 scripts + remaining entries = 10269 total gml files minus child-inline caveats, 661 room JSONs, 2860 sprite dirs, 325 sounds, 13 tilesets, 14 fonts, 7 shaders); `project.json` parses and its asset order arrays match `decompiled/metadata/asset_indices.json`. Run: FAIL (no tree yet).

- [ ] **Step 2: Write `docs/tree-format.md`**

Pin every decision: exact decompiled GML verbatim (no reformatting — diffability against originals), numeric asset refs stay numeric in Phase 1 (enrichment is a separate annotated pass in Task 6), sprite meta.json schema `{targetX,targetY,targetW,targetH,frames,speed,type,textureGroup}`, room JSON = passthrough of our lossless extraction format.

- [ ] **Step 3: Scaffold build.py**

`python3 tools/treebuilder/build.py` creates tree/ skeleton + project.json from `decompiled/metadata/` (asset orders copied verbatim — this pins index stability). Test still fails on content, passes on project.json. Commit scaffold.

### Task 4: Tree builder — full asset population

**Files:**
- Modify: `tools/treebuilder/build.py`
- Create: `tools/tests/test_tree_content.py`

**Interfaces:**
- Consumes: `decompiled/` artifacts (code entries, audio, sprites, textures, tilesets, fonts, shaders, strings, room JSONs, script_grid_decoded.csv).
- Produces: complete tree/ passing layout + content tests.

- [ ] **Step 1: Failing content test**

`test_tree_content.py`: (a) every gml file byte-identical to its `decompiled/code/CodeEntries/` source; (b) sprite meta.json targetX/Y matches TPAG extraction metadata for a sample of 20 sprites incl. multi-frame; (c) every sound file decodes (wav via wave module, ogg via file magic + size>0) and `_groups.json` audiogroup assignment matches original extraction metadata; (d) shader pairs exist for all 7 shaders with non-empty vsh+fsh; (e) room JSON count 661 with tile layer data present in rooms that use tiles (sample-verify rm_0-family).

- [ ] **Step 2: Implement copiers**

build.py sections per asset class. Copy semantics: hardlink where possible (tree is large; same filesystem) fallback copy. Sprites: copy frames + synthesize meta.json from `decompiled/metadata/sprites` + TPAG data. Sounds: from `decompiled/audio/` preserving names; write `_groups.json` from sound metadata. Rooms: copy from `decompiled/metadata/rooms/`.

- [ ] **Step 3: Run tests green, commit**

```bash
git add tools/ && git -c user.name=fabzter -c user.email=fabzter@users.noreply.github.com commit -m "Tree builder: full asset population"
```

### Task 5: Rebuild — complete donor+patch builder

**Files:**
- Modify: `tools/vstool/RebuildCommand.cs`
- Create: `tools/tests/test_rebuild_structure.py`

**Interfaces:**
- Consumes: tree/ + `original/data.win`.
- Produces: `vstool rebuild --tree tree/ --donor original/data.win --out out/data.win` + audiogroup .dat passthrough; structural equality report.

- [ ] **Step 1: Structural test-first**

`test_rebuild_structure.py` runs a python-struct parse of both data.win files' FORM chunk directories: same chunk list/order; per-chunk item counts equal (sounds 325, sprites 2860, objects 1196, rooms 661, code entries 10269, strings within-delta); asset order arrays byte-equal for SPRT/SOND/OBJT/ROOM. Initially FAIL (rebuild incomplete).

- [ ] **Step 2: Extend RebuildCommand**

Beyond Task 2's code-only rebuild: recompile GML from `tree/gml/` (bytecode-pinned entries per strategy: copy original bytecode verbatim); verify sprites/sounds/rooms unchanged since donor carries them (tree edits are future — the builder must REPLACE donor assets with tree versions where they differ, hashing to detect). Audiogroup .dat files copied beside output.

- [ ] **Step 3: Green + commit**

### Task 6: Enrichment passes (names + enums, reversible)

**Files:**
- Create: `tools/treebuilder/enrich.py`
- Create: `tools/tests/test_enrichment.py`

**Interfaces:**
- Consumes: tree/, `docs/enum-analysis.md` renaming tables, `decompiled/metadata/asset_indices.json`.
- Produces: enriched GML in-place + `tree/gml/_enrichment.json` reverse map; compilability must not regress.

- [ ] **Step 1: Failing test**

`test_enrichment.py`: sample assertions — in obj_player events, state constant 6 appears as named enum member per enum-analysis table; `107` in push-sound context appears as `snd_push`; `_enrichment.json` round-trip restores exact original text for 50 sampled files.

- [ ] **Step 2: Implement conservative rewriting**

Rewrite only confidence-rated mappings from enum-analysis.md; asset refs only where audio/sprite context is unambiguous (assignment to known asset-typed builtin args, `audio_play_sound(<num>)` positions). Everything logged in `_enrichment.json`. UnknownEnum: emit a real GML enum declaration script per enum-analysis table and rewrite member accesses — ONLY if compile-verified after (fallback: leave synthetic).

- [ ] **Step 3: Compile-verify enriched tree**

`vstool rebuild` on enriched tree must produce zero NEW compile failures vs Task 5 baseline; differential playback re-run must stay zero-diff. This is the gate that makes enrichment safe.

- [ ] **Step 4: Commit**

### Task 7: Differential verification loop — automated gate

**Files:**
- Create: `tools/verify/differential.sh`
- Create: `tools/verify/playback_suite.json`
- Create: `docs/verification-loop.md`

**Interfaces:**
- Consumes: `vstool rebuild` output, `spikes/butterscotch-vs/` + `spikes/gmrunner/` builds.
- Produces: single command `tools/verify/differential.sh` → exit 0/1 + report; the permanent regression gate for all future tree edits.

- [ ] **Step 1: Extend playback suite**

`playback_suite.json`: the spike's title→dungeon-floor input sequence + additions: pause/menu open-close, save-write-verify cycle, one pushable-object interaction. Format = Butterscotch fork's input playback format (inspect `spikes/butterscotch-vs/` for exact mechanism first).

- [ ] **Step 2: differential.sh**

Runs: rebuild → butterscotch playback on original & rebuilt → compare (room sequence, zero errors, frame-state dumps at checkpoints) → gmrunner `--smoke` on rebuilt (661 rooms zero errors). All artifacts under `out/verify/<timestamp>/`. Exit 1 on any divergence with a diff summary.

- [ ] **Step 3: Prove the gate catches regressions**

Tamper test: introduce a deliberate one-line GML behavior change (e.g. invert a gravity constant in obj_player step), confirm differential.sh exits 1 and names the divergence; revert. This proves the loop protects modding.

- [ ] **Step 4: Docs + commit**

`docs/verification-loop.md`: how to use, what it covers, known blind spots (music loop points, visual fidelity — deferred to Phase 4 tiers). Commit.

---

## Update 2026-11-27 (post-planning): oracle breakthrough upgrades verification

Spike 4 (moderngm-test) proved Void Stranger boots fully in-game on the 2023.6-generation
official runner (DELTARUNE's) — the whole-game oracle spike 3 couldn't achieve on 2023.4.
Consequence for Task 7: in addition to original-vs-rebuilt on Butterscotch, the rebuilt
data.win can ALSO be played back on the official-runner oracle, giving a second independent
runner reference. Tier B/C fidelity comparisons in Phase 4 gain a real deterministic-ish
baseline (visual checkpoints vs oracle captures). Task 7's differential.sh gains one
additional optional stage: oracle playback comparison — implementer should wire it as a
non-blocking informational stage (oracle input injection mechanism is unproven; the stage
may initially be manual-capture comparison).

## Self-Review Notes (completed 2026-11-27)

- Spec coverage: Phase 1 ✓ (Tasks 3-4), Phase 2 M0 ✓ (Task 2), rebuild ✓ (Task 5), verification ✓ (Task 7), enrichment/modding groundwork ✓ (Task 6, part of Phase 5 but zero-cost here since compile-verify infrastructure exists). Save-compat and Phase 3-4 explicitly deferred to later plans.
- Type consistency: `vstool` command names (compile-check, rebuild) consistent across tasks; tree paths consistent.
- Known gaps accepted: vstool API names inside UndertaleModLib left to implementer with reflection-probe instruction (they cannot be known without probing; plan pins the constraint instead). Butterscotch input-playback format left to inspect — it exists in spikes/, exact JSON schema is implementer-discovered, mechanism pinned.
- Proportion: plan is decisions-heavy, bodies minimal.
