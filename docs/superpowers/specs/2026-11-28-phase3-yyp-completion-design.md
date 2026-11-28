# Phase 3 — .yyp Completion + GameMaker IDE Compile: Design

Date: 2026-11-28. Status: DRAFT pending user approval.
Parent spec: `2026-11-27-native-macos-recompile-design.md` (APPROVED) — this document
elaborates its Phase 3 only; nothing here supersedes it except where explicitly noted.

## Intent and why

Produce a GameMaker project (.yyp) generated **from the canonical `tree/`** that compiles
in GameMaker IDE 2024.14 into a native arm64 `Void Stranger.app` (VM first). The tree
remains the single source of truth: modder edits in `tree/` must flow both to the
data.win rebuild loop (done, merged) and to the IDE project.

## Evidence base (spike-verified 2026-11-28, before this design)

The `spikes/splitgm-out/void_stranger.yyp` scaffold was compiled headless with Igor
(runtime 2024.14.2.255) after reverse-engineering the anti-automation handshake:

1. **The scaffold structurally loads and links** in the real compiler
   (`+++ GMSC serialisation: SUCCESSFUL LOAD AND LINK TIME: 2843ms`). .yyp format,
   object/room/sprite/sound wiring all accepted.
2. **Compilation fails on exactly ONE error class**: 4,042× `enum reference 'Value_N'
   does not exist in 'UnknownEnum'` + 465× `enum "UnknownEnum" has already been defined`.
   Zero other error classes. Missing tilesets/fonts/shaders/extensions are NOT
   compile-fatal — they are runtime/content gaps.
3. The compile otherwise completes end-to-end: texture pages built, data.win chunks
   written, 325 sounds + 2,860 sprites ingested. AssetCompiler exits 1 purely on the
   GML errors.
4. 142 tree files still carry residual `UnknownEnum.Value_N` after Task-6 enrichment
   (27 distinct values; the same 26-27 values the IDE complains about); 466 tree files
   each carry their own inline copy of the enum declarations.
5. Igor+handshake+license = fully automated compile loop (~20-30s per VM compile).

## Goals

1. `Void Stranger.app` — native arm64, VM build, compiled by GameMaker IDE from a
   tree-generated .yyp, bootable on this host.
2. Behavioral fidelity proven with the existing Tier-A machinery: playback diff of the
   IDE artifact against the original (and/or against the data.win rebuild).
3. Regenerable: `tools/` generator produces the .yyp from `tree/` + SplitGM scaffold
   deterministically; iterating enum/asset fixes is a rebuild, not manual IDE surgery.
4. Compile loop automated: one command = regenerate .yyp → Igor compile → parsed error
   report.

## Non-goals

- YYC compilation (deferred — VM first per parent spec).
- Music loop-point fidelity, visual polish audits (Phase 4 tiers).
- Shipping/redistributing anything (all outputs local, copyrighted content gitignored).
- Perfect semantic enum naming in the first pass (see approach decision below).

## Anti-goals

- Hand-edits inside the GameMaker IDE that are not reproducible from the generator —
  any manual repair must be folded back into the generator or the tree.
- Enum resolution that changes runtime semantics (a wrong state constant is worse than
  an ugly-but-correct one).
- Silent loss of tile/font/shader content: whatever cannot be reconstructed must be
  loudly reported, not absent.

## Approaches considered

### Enum canonicalization (the compile gate) — USER DECISION 2026-11-28

**(b) conservative-then-improve — CHOSEN.** First pass: resolve only provable
references using the existing enum-analysis evidence rules; for every unprovable
`UnknownEnum.Value_N`, synthesize a semantics-preserving member (e.g.
`pstate.unknown9`) inside the correct canonical enum — compiles, behaviorally identical
by construction, ugly. Then improvement pass (user: "after make it better by running
a"): best-effort resolution of the synthesized members using richer evidence
(per-object-family state-machine analysis, cross-reference of usages), each promotion
individually verified by the data.win differential gate.

Rejected: (a) best-effort-first — blocks the compile on ambiguous cases and risks
semantic drift where evidence is thin; (c) leaving `UnknownEnum` as one big enum with
numbered members — compiles but forfeits all semantic value and masks cross-domain
confusion.

### .yyp generation

**Post-process the validated SplitGM scaffold — CHOSEN (my call).** The scaffold is
empirically load-and-link sound; regenerating .yy structures from scratch would
re-solve problems SplitGM already solved (folder structure, resource ordering, object
event wiring, sprite/sound authoring shims). The generator therefore:

1. Copies/refreshes the scaffold (`spikes/splitgm-out` → `yyp/` working dir).
2. Overwrites every GML file from enriched `tree/gml` (+ enum canonicalization layer).
3. Injects the unrepresented asset classes from `tree/` + extraction metadata:
   - **room tile layers** — critical: reconstruct tile-layer JSON in room .yy files
     from lossless `tree/rooms/*.json` (tiles are level geometry; without them rooms
     are empty);
   - **tilesets + backgrounds** — .yy + texture wiring;
   - **fonts** — 14 fonts (font textures exist in extraction; GameMaker fonts need
     regeneration or embedded texture fonts — resolved during implementation);
   - **shaders** — 7 GLSL_ES shader pairs, sources already extracted;
   - **texture-group assignments** — fidelity of paging, performance-relevant only;
   - **Steamworks extension** — stub extension satisfying `steam_*` calls
     (no-op/deterministic returns); real Steamworks is out of scope, game gates
     features behind `steam_initialised()` which must return false.
4. Writes loud reports for anything uninjectable.

Rejected: (b) extending SplitGM.Core itself — C# upstream we don't control, slower
iteration, and its reconstruction model doesn't consume our tree; (c) full custom .yy
writer — re-solves the validated 60% for no benefit.

### Verification

Tier A automated: the IDE artifact is a data.win in disguise (VM build) — the
**same playback-diff machinery** compares it against the original. Oracle: the IDE
artifact itself is authoritative-generation; comparison target is the ORIGINAL
Windows data.win played in Butterscotch (existing harness). Boot smoke of the .app
via gmrunner --smoke is impossible (gmrunner reads data.win, which is fine — the
artifact CONTAINS a data.win we can extract or compile standalone) — implementation
detail settled in the plan.

## Constraints

- GameMaker free tier: VM macOS export allowed; no YYC on free tier? — VERIFY during
  implementation (affects nothing in Phase 3 since VM is first anyway).
- Igor automation: token file must be refreshed before each compile (~27h expiry);
  both temp locations written; documented in the managed skill.
- All copyrighted output stays gitignored (`yyp/`, `out/`).
- GameMaker 2024.14 target schema: SplitGM already targets modern repair schema;
  format drift handled in the repair loop.

## Milestones

- **M3.1** — enum canonicalization complete: zero `UnknownEnum` in tree, single
  canonical declarations, data.win differential gate still green (semantics preserved).
- **M3.2** — .yyp generator complete: tiles/fonts/shaders/extension injected, loud
  report clean, Igor compiles to completion with zero GML errors.
- **M3.3** — `Void Stranger.app` boots to in-game; Tier-A playback comparison green
  against the original.
- **M3.4** (the "make it better" pass) — synthesized `unknownN` enum members promoted
  to semantic names where evidence supports it; each batch re-verified through both
  the data.win gate AND the Igor compile.

## Open implementation questions (builder-settleable unless flagged)

- Exact room .yy tile-layer JSON schema in 2024.14 (extract from scaffold rooms +
  runtime .yy inspection).
- Font strategy: texture-font reconstruction vs bitmap font regeneration.
- Whether SplitGM's scaffold GML filenames map 1:1 to tree gml filenames or need the
  reverse-map.
- Steamworks stub surface: exact set of `steam_*` functions called (enumerable from
  extraction metadata).


## Builder-check resolutions (2026-11-28) — all five questions RESOLVED by spike

The enum-neutralization + packaging spike (compile attempts 3-5) answered every
builder-check question empirically:

1. **Unassignable enum values** — resolution rule: use the maximally-evidenced
   family enum per reference site; truly homeless values go to a synthetic
   catch-all `unknownvalue` enum (named members, never bare collisions). Movement
   between families is compile-safe (integers), so the improvement pass can
   reassign freely.
2. **Font injection feasibility** — NOT blocking M3.3: the compiled game boots
   to game-start with FONT/SHDR/BGND chunks empty; the ONLY boot blocker found
   is the missing `voidstranger_data.csv` Included File. Fonts are fidelity, not
   boot. Micro-spike still warranted during implementation but off the critical path.
3. **End-to-end .app export** — PROVEN. Headless Igor produces a working
   `Void Stranger.app` end-to-end with zero manual steps. Details:
   - blank `option_mac_signing_identity` → packaging skips signing, BUT the
     runner's original (mutated) signature must then be refreshed —
     `codesign --force --deep --sign -` ad-hoc re-sign is a required post-package
     step (LaunchServices refuses otherwise, NSCocoaErrorDomain 256);
   - the runner binary cannot be exec'd directly — silent instant exit; must be
     launched via `open -n` (LaunchServices), optionally with
     `--args -debugoutput <log> -output <log>` which yields a full engine debug log;
   - scaffold needs `options/mac/options_mac.yy` (GMMacOptions format, verified
     against live open-source projects) — missing options = fatal defaults
     (`Developer ID Application:` signing identity + unexpanded `${project_name}`);
   - the final pscp copy-back crashes Igor (rc=1) AFTER the .app is complete in
     `~/gamemakerstudio2/GM_MAC/<name>/` — output collection must read from there,
     not from `--of`.
4. **Scaffold reproducibility** — SplitGM version is v0.5.1.0 (zip download,
   reproducible via harness in spikes/) but the pipeline treats the scaffold as a
   FROZEN SNAPSHOT input: copy `spikes/splitgm-out` as the base, layer injections
   on top. Regeneration from clean checkout = re-run harness with pinned SplitGM;
   documented, not re-verified every build. (Builder call.)
5. **M3.3 Tier-A comparison target** — the VM artifact embeds `game.ios` = a
   standard data.win-format file (verified: runner loads it, chunk processing
   identical). Playback-diff in Butterscotch compares GML+assets faithfully.
   Native-runtime input injection is Phase-4 territory EXCEPT boot verification:
   the engine debug log (`-debugoutput`) already exposes room-entry and error
   lines — boot smoke = launch + parse log, automatable today.

## Boot-blocker inventory (from spike debug log, ordered)

1. `voidstranger_data.csv` — must ship as Included File in the .yyp (original
   game's boot localization/data csv, buffer_load'ed at game start by obj_begin).
   Tree has it (tree/textdb/voidstranger_data.csv) — injection is trivial.
2. Everything else (tiles/fonts/shaders/extension) is fidelity-layer, not boot —
   the engine reaches obj_begin's game-start event with empty FONT/SHDR/BGND chunks.
