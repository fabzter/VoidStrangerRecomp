# Phase 3 — .yyp Completion + GameMaker IDE Compile: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a GameMaker project from the canonical `tree/` that compiles headless into a bootable, fidelity-injectable native arm64 `Void Stranger.app`, then verify it behaviorally.

**Architecture:** A Python generator (`tools/yypgen/`) layers onto the frozen SplitGM scaffold: canonicalized tree GML overwrites scaffold GML, missing asset classes (tiles/fonts/shaders/included-files/extension-stub/options) are injected from tree + extraction metadata, and a driver script runs the Igor compile→package→ad-hoc-resign→boot-verify loop. Behavioral proof reuses the merged Butterscotch playback-diff machinery against the artifact's embedded `game.ios`.

**Tech Stack:** Python 3 (generator + tests), GameMaker Igor CLI (runtime 2024.14.2.255), existing `tools/verify/` harness, existing `tools/treebuilder` enrichment modules.

**Spec:** `docs/superpowers/specs/2026-11-28-phase3-yyp-completion-design.md` — read it first; spike evidence and builder-check resolutions there are normative.

## Global Constraints

- Work happens on a NEW branch/worktree per using-git-worktrees (`phase3-yyp`), off master `abf4f0d`.
- `tree/` is the source of truth. No hand-edits in the .yyp output that can't be regenerated; the yyp output dir `yyp/` is a build artifact — gitignore it.
- Copyrighted content (`spikes/`, `tree/`, `original/`, `decompiled/`, `yyp/`, `out/`) stays gitignored forever; commit tooling + docs only.
- Igor invocation contract (verified, from design doc): platform token `mac`; fresh `__YYGMS2__` int32-LE token (unixtime+51268+rand<100000) in BOTH `--temp` dir and `$TMPDIR` before every compile; `--uf`/`--lf` = `~/Library/Application Support/GameMakerStudio2/faboster_3390632[/licence.plist]`; Igor exit 1 is normal — success is judged by artifacts + log parsing, not exit code.
- Long compiles (~25–125s) MUST run as backgrounded bash jobs or eval-python subprocesses — never in 30s eval cells, never foregrounded (watchdog SIGKILL).
- Semantics rule for enums: any `UnknownEnum.Value_N` replacement MUST evaluate to the identical integer N — no behavioral drift. The data.win differential gate (`tools/verify/differential.sh`) must stay green after every enum batch.
- GameMaker .yy files are lenient JSON (trailing commas, `$GMType` discriminator keys, `%Name`). Writer must emit trailing commas exactly like the reference format.

## Review Focus

1. **Tile data round-trip corruption** — tile-layer serialization (compression format) is reverse-engineered, not documented; a wrong encoding compiles fine but renders wrong geometry. Expected: decoded tile-grid equality vs original data.win per room+layer (byte equality impossible across compiler generations — see Task 5 step 5), verified in Task 5.
2. **Enum domain cross-contamination** — the menu files collapse two domains (element types vs page ids, enum-analysis.md §2); naive per-number resolution assigns wrong families. Expected: page-id references resolve to `menu_page` members, type references to `menu_element`, verified by usage-context rules in Task 1.
3. **Sprite/font texture paging mismatch** — injected assets reference texture pages; wrong TPAG/grouping changes visual output silently. Expected: compile-time texture-group assignments mirrored from extraction metadata; loud report if a reference can't resolve (Task 4).
4. **Included-file path semantics** — `buffer_load("voidstranger_data.csv")` resolves relative to the runner's working dir; wrong Included Files placement = boot crash identical to the spike's. Expected: boot verification reaches rm_00 with zero errors in the engine debug log (Task 7).
5. **Steamworks call surface** — unstubbed `steam_*` calls crash at runtime in menus/achievements paths, long after boot. Expected: the stub extension covers every `steam_*`/`steamworks` symbol referenced in tree GML — enumerated exhaustively in Task 6, verified by the playback suite reaching pause-menu states in Task 8.

---

### Task 1: Enum canonicalization core — analysis + transform engine

**Files:**
- Create: `tools/yypgen/enums.py`
- Test: `tools/tests/test_yypgen_enums.py`

**Interfaces:**
- Consumes: `tree/gml/*.gml`, `tree/gml/_enrichment.json`, `docs/enum-analysis.md` tables (hardcoded into enums.py as data — the analysis doc is frozen evidence).
- Produces: `canonicalize_enums(src: str, file_id: str) -> tuple[str, list[Resolution]]` where `Resolution = namedtuple('Resolution', ['original','replacement','rule','confidence'])`; `CANONICAL_DECLS: dict[str, str]` mapping enum name → declaration text; `write_canonical_decls() -> str` returning the single enum-declaration GML block to inject.

Design rules (from spec + enum-analysis.md):
- Five family enums `pstate`, `estate`, `ostate`, `nstate`, `menutype` (element types) + `menu_page` + catch-all `unknownvalue`. Each declaration lists members with EXPLICIT integer values matching the analysis tables; holes documented in analysis (pstate 2,3,4,5,24) stay holes.
- Resolution rules in priority order: (1) already-resolved members from `_enrichment.json` stay; (2) usage-context evidence — same rules enrichment used (`obj_player.state` reads → pstate, `e_state` → estate, `o_state` → ostate, `n_state` → nstate, menu grid column-1 → menutype, menu page-transfer payloads/indices → menu_page); (3) per-file declaration-hole inference — a value outside every family table goes to `unknownvalue.unknown_N` (= same int).
- `unknownvalue` members named `unknown_N` with explicit `= N`.

- [ ] **Step 1: Write failing tests** covering: (a) stripping multi-line `enum UnknownEnum {...}` blocks incl. the exact obj_player Step_0 shape; (b) `state = UnknownEnum.Value_9` in obj_player Create context → `pstate.spawn`; (c) a menu page-transfer payload `Value_0` in the `[label, TRANSFER, Value_0]` grid context → `menu_page.main`; (d) a value with no evidence → `unknownvalue.unknown_N` preserving N; (e) integer-identity invariant: every replacement's declared value == original N; (f) no double-declaration: output contains zero `enum UnknownEnum` blocks.
- [ ] **Step 2: Run tests — verify fail** (`python3 tools/tests/test_yypgen_enums.py`)
- [ ] **Step 3: Implement enums.py** — declaration-strip regex (multiline, verified against corpus), context-classifier per evidence rules, canonical decl tables transcribed from enum-analysis.md §4.
- [ ] **Step 4: Run tests — verify pass**
- [ ] **Step 5: Corpus dry-run report** — run over all 10,134 tree gml files IN MEMORY (no writes): total substitutions, per-rule counts, files with remaining `UnknownEnum` tokens after transform (must be 0), distinct unknowns synthesized. Print report.
- [ ] **Step 6: Commit** (`git add tools/yypgen/enums.py tools/tests/test_yypgen_enums.py`)

### Task 2: Apply canonicalization to tree + data.win gate green

**Files:**
- Create: `tools/yypgen/apply_enum_canon.py`
- Modify: `tree/gml/*.gml` (mechanical, via script), `tree/gml/_enrichment.json` (append provenance)
- Test: `tools/tests/test_enum_canon_corpus.py`

**Interfaces:**
- Consumes: `enums.canonicalize_enums` from Task 1.
- Produces: transformed `tree/gml` with zero `UnknownEnum` tokens; `tree/gml/scripts/gml_GlobalScript_enum_decls.gml` (new canonical declaration file, matching tree naming conventions); `_enrichment.json` gains `enum_canon` provenance section.

- [ ] **Step 1: Write failing test**: corpus invariants — zero `UnknownEnum` in tree/gml; exactly one file containing `enum pstate`; every synthesized `unknownvalue.unknown_N` has a matching declaration `unknown_N = N`; enrichment hardlink/topology invariants still hold (atomic replace-write per tree rules).
- [ ] **Step 2: Run — verify fail** (tree not yet transformed)
- [ ] **Step 3: Implement apply_enum_canon.py** — walks tree/gml, applies transform, writes atomically, creates canonical decls script file, appends provenance.
- [ ] **Step 4: Run apply + test — verify pass**
- [ ] **Step 5: THE GATE** — run `bash tools/verify/differential.sh` (backgrounded, ~4min). PASS = semantics preserved. FAIL = analyze divergences; wrong enum resolution is the prime suspect — fix resolution rules, never the test.
- [ ] **Step 6: Run remaining suites** — `test_enrichment.py`, `test_tree_content.py` must stay green (note: they may need expectation updates if they pin UnknownEnum content; updating tests to match the new canonical reality is correct, document why).
- [ ] **Step 7: Commit**

### Task 3: yypgen scaffold layer — copy, GML overwrite, macOS options, included csv

**Files:**
- Create: `tools/yypgen/generate.py`, `tools/yypgen/options_mac.py`
- Test: `tools/tests/test_yypgen_scaffold.py`

**Interfaces:**
- Consumes: frozen scaffold `spikes/splitgm-out/` (snapshot — copy, never mutate source), canonicalized `tree/gml/`, `tree/textdb/voidstranger_data.csv`.
- Produces: `generate.build(outdir='yyp/')` writing complete .yyp project dir; mapping report json. Key behaviors:
  - GML overwrite: object events map `tree/gml/gml_Object_<obj>_<Event>.gml` → `objects/<obj>/<Event>.gml`; scripts `tree/gml/gml_GlobalScript_<name>.gml` → `scripts/<name>_sgm3/<name>_sgm3.gml` (verify exact scaffold naming empirically; mismatches loud-reported); canonical decls file → `scripts/enum_decls_sgm3/` + register in .yyp resources + resource_order.
  - `.yyp` `IncludedFiles` gains entry for `voidstranger_data.csv` with file copied into `datafiles/` (format per lenient-GM-JSON reference — implementer verifies against a live reference project fetch).
  - `options/mac/options_mac.yy` written (GMMacOptions; the exact dict from the spike is in the design doc evidence — ad-hoc signing, arm64, display name "Void Stranger", version 1.1.3.0, app_id com.voidstranger.recomp).

- [ ] **Step 1: Write failing tests**: output dir structure invariants — every tree gml file has a destination in the yyp (or loud unmapped entry); csv present in datafiles + registered in IncludedFiles; options_mac.yy parses and has blank signing identity; the enum_decls script registered in both `resources` and `resource_order` (or file, whatever format scaffold uses — implementer inspects).
- [ ] **Step 2: Run — verify fail**
- [ ] **Step 3: Implement generate.py + options_mac.py**
- [ ] **Step 4: Run — verify pass**
- [ ] **Step 5: Compile probe** — run the Igor loop once (backgrounded). Judge: GML error count in log must be 0; note all non-GML errors for later tasks. This step's success criterion is ONLY zero-GML-errors, not packaging.
- [ ] **Step 6: Commit**

### Task 4: Igor driver + packaging pipeline

**Files:**
- Create: `tools/yypgen/igor.py` (token writer, compile runner, log parser), `tools/yypgen/package.py` (ad-hoc re-sign, artifact collection from `~/gamemakerstudio2/GM_MAC/<name>/`)
- Test: `tools/tests/test_yypgen_igor.py`

**Interfaces:**
- Consumes: built `yyp/` from Task 3.
- Produces: `igor.compile(project_dir) -> CompileReport` (gml_errors: list, other_errors: list, artifacts: dict); `package.collect_and_sign(name='void_stranger') -> Path` returning the signed .app path; CLI driver `tools/yypgen/build_app.py` chaining Task 3 generate + compile + collect.

- [ ] **Step 1: Write failing tests** — token file format (4-byte LE int, freshness window math); log parser correctly extracts `Error : gml_...(line) : msg` lines vs other errors; parser treats Igor rc=1 as non-fatal when artifact exists.
- [ ] **Step 2: Run — verify fail**
- [ ] **Step 3: Implement igor.py + package.py**
- [ ] **Step 4: Run — verify pass**
- [ ] **Step 5: Full pipeline run** — `build_app.py` end-to-end: signed `Void Stranger.app` produced. Verify: `codesign --verify --deep --strict` passes on the artifact.
- [ ] **Step 6: Commit**

### Task 5: Tile layers + tilesets injection

**Files:**
- Create: `tools/yypgen/tiles.py`
- Test: `tools/tests/test_yypgen_tiles.py`

**Interfaces:**
- Consumes: `tree/rooms/*.json` (tile layer entries: `tileData` jagged rows, `tilesWide/High`, `tileset`, offsets/depth), `tree/tilesets/` + extraction tileset metadata, texture PNGs from `tree/`.
- Produces: `tiles.inject(project_dir, report) -> None` — writes `tilesets/<name>/` dirs (.yy + texture), injects `GMRTileLayer` entries into room .yy files, registers tilesets in .yyp resources + texture groups. Tile data serialized in the modern format (compressed RLE `TileCompressedData` + `TileDataFormat`, or raw `TileData` if the compiler accepts legacy format — implementer determines empirically which the 2024.14 compiler round-trips correctly; the verification is byte-level, not format loyalty).

- [ ] **Step 1: Format recon step** — inspect 2-3 open-source reference tile layers (already fetched evidence in plan context: compressed format is signed-int RLE rows); write the decoder/encoder pair as pure functions with round-trip property tests BEFORE touching the project.
- [ ] **Step 2: Write failing tests** — encode/decode round-trip on reference samples; tileset .yy required keys; room injection preserves all existing instance layers.
- [ ] **Step 3: Implement tiles.py**
- [ ] **Step 4: Run — verify pass**
- [ ] **Step 5: THE semantic verification** — compile, extract `game.ios`, decode tile-layer arrays (uint grids) from BOTH original data.win and game.ios with the SAME reader (UndertaleModLib reads both serialization generations), compare per-room per-layer. Grill resolution 2026-11-28: raw byte comparison is impossible-by-construction — the 2024.14 compiler's ROOM serialization differs generationally from the 2023-era original (proven: OBJT chunk byte-size-identical at 641288 both sides while ROOM differs even pre-injection; TXTR always regenerates). Decoded-array equality is the strongest achievable correctness claim; combined with Task 8's behavioral playback diff it pins tile encoding completely. Any tile-grid mismatch = FAIL. Report: rooms exact/total.
- [ ] **Step 6: Commit**

### Task 6: Fonts, shaders, backgrounds, Steamworks stub

**Files:**
- Create: `tools/yypgen/fonts.py`, `tools/yypgen/shaders.py`, `tools/yypgen/steamstub.py`
- Test: `tools/tests/test_yypgen_assets2.py`

**Interfaces:**
- Consumes: `__SplitGM_Unrepresented/` details files + `tree/` fonts/shaders/backgrounds + extraction metadata; tree GML for steam symbol enumeration.
- Produces: injected font/shader/background assets in the .yyp; `extensions/SteamworksStub/` extension declaring every `steam_*` symbol referenced anywhere in tree GML (enumerated by grep over tree) as no-op GML or native-stub functions returning deterministic failure values (`steam_initialised()` → false semantics).
- Font strategy decision (implementer, evidence-driven): modern GM fonts are compile-time-generated; extraction has glyph textures+metrics. Try texture-font injection first (font .yy referencing extracted glyph texture); if the compiler strips it, fall back to a default-font substitution + loud report. The boot path uses fonts only for rendering — never blocking.

- [ ] **Step 1: Write failing tests** — steam symbol census completeness (every `steam_` token in tree GML has a stub); shader .yy pairs reference extracted GLSL sources verbatim; font injection loud-report lists any font that fell back.
- [ ] **Step 2: Run — verify fail**
- [ ] **Step 3: Implement the three modules**
- [ ] **Step 4: Run — verify pass**
- [ ] **Step 5: Compile probe** — zero GML errors maintained; fonts/shaders/backgrounds chunks non-empty in the compile log (evidence: `Writing Chunk... FONT size` > 0 etc.).
- [ ] **Step 6: Commit**

### Task 7: Boot verification loop

**Files:**
- Create: `tools/yypgen/bootcheck.py`
- Test: `tools/tests/test_yypgen_bootcheck.py`

**Interfaces:**
- Consumes: signed .app from Task 4 pipeline.
- Produces: `bootcheck.verify(app_path, timeout=30) -> BootReport` — launches via `open -n <app> --args -debugoutput <tmp log> -output <tmp log>`, waits, kills `Mac_Runner`, parses debug log. PASS criteria: log shows `Run_Start`, room-entry for the first room, ZERO `ERROR` lines after `Run_Start`. Failures classified: csv-missing / crash-before-start / runtime-GML-error.

- [ ] **Step 1: Write failing tests** — log parser against the spike's captured debug.log fixtures (copy both a failure log and a synthetic passing log into test fixtures).
- [ ] **Step 2: Run — verify fail**
- [ ] **Step 3: Implement bootcheck.py**
- [ ] **Step 4: Run — verify pass**
- [ ] **Step 5: Live boot verify** — full pipeline → boot PASS reaching first room error-free. Screenshot evidence captured via `screencapture` into `out/yyp-boot/`.
- [ ] **Step 6: Commit**

### Task 8: Tier-A behavioral verification of the IDE artifact

**Files:**
- Create: `tools/verify/ide_diff.sh` (thin orchestration reusing playback_diff.py)
- Test: extend `tools/tests/test_verification_gate.py` or new `test_ide_diff.py`

**Interfaces:**
- Consumes: `game.ios` from the built .app `Contents/Resources/` (or compile cache); original `original/data.win`; existing `playback_diff.py` + `playback_suite.json`.
- Produces: playback diff report original-vs-IDE-artifact. PASS = same verdict shape as the merged gate (room sequence, state dumps, saves modulo wall-clock masks).

- [ ] **Step 1: Write failing test** — orchestration extracts game.ios correctly (fixture or live), report schema matches playback-diff.
- [ ] **Step 2: Implement ide_diff.sh** — extract game.ios, run playback_diff.py original-vs-ide.
- [ ] **Step 3: Run live** — PASS verdict. Divergences are REAL bugs in the generation pipeline (enum resolution prime suspect) — investigate and fix at the source.
- [ ] **Step 4: Commit**

### Task 9: Enum beautification pass (the "make it better" improvement)

**Files:**
- Modify: `tools/yypgen/enums.py` (evidence tables), `tree/gml/*.gml`
- Test: extend `tools/tests/test_enum_canon_corpus.py`

**Interfaces:**
- Consumes: everything prior. This is the user-approved improvement pass over Task 1/2's conservative baseline.
- Produces: promoted semantic names for `unknownvalue.unknown_N` members where evidence supports it; each promotion documented with its evidence in `docs/enum-analysis.md` (append §6).

- [ ] **Step 1: Inventory** — list all synthesized `unknown_N` members corpus-wide with usage contexts (file, line, surrounding code).
- [ ] **Step 2: Batch-promote** with per-case evidence;conservative cases stay unknown (that is a valid permanent state, documented).
- [ ] **Step 3: BOTH gates green** — data.win differential gate AND Igor compile + boot verify must pass after each batch (or one final batch, implementer's call — but report must show both).
- [ ] **Step 4: Commit**

### Task 10: Pipeline hygiene + docs + cleanup

**Files:**
- Modify: `.gitignore` (yyp/), `docs/tree-format.md` (enum canon notes), `docs/verification-loop.md` (ide diff)
- Create: `docs/yypgen.md` — user-facing: how to regenerate + compile + boot-verify
- Test: suites stay green

- [ ] **Step 1: Cleanup pass** — remove stray `"agent:/` artifact file at repo root (moved to .superpowers scrap); verify nothing copyrighted is tracked (`git ls-files` audit against original/decompiled/spikes/tree/yyp paths).
- [ ] **Step 2: Write docs/yypgen.md** — the modder-facing workflow: edit tree → data.win gate → build_app → boot verify.
- [ ] **Step 3: Update managed skill** — gamemaker-datawin-decompile-pipeline gains: options_mac requirement, ad-hoc resign, boot-check technique, tile compression format findings, font verdict.
- [ ] **Step 4: All suites green + full gate + full Igor pipeline one final time.**
- [ ] **Step 5: Commit**

---

## Self-review notes (ran 2026-11-28)

- Spec coverage: M3.1→Tasks1-2, M3.2→Tasks3-6, M3.3→Tasks7-8, M3.4→Task9. Hygiene Task 10.
- Type consistency: interfaces blocks cross-checked — enums canonicalize consumed in T2/T3; igor.compile consumed by T4/T5/T6 probes; bootcheck consumes package output.
- Review focus items each pinned: tiles→T5 step5, menu enum domains→T1 step1c, texture groups→T4/T5 loud reporting, csv boot→T7, steam surface→T6 step1/T8.
