# Void Stranger — Decompilation Report

Date: 2026-11-27. Source: legally owned Steam copy, game version **1.1.3** (per readme_vs.txt).
Provenance: `original/SHA256SUMS.txt` (data.win sha256 `100c1dc1…`, VoidStranger.exe `4b58f25f…`).

## 1. Target identity

| Fact | Value |
|---|---|
| Engine | GameMaker Studio 2, IDE/runtime ~**2023.4-era** (GEN8 major=2023 minor=6; mod community targets 2023.4.0.84/2023.4.0.113 for merge compat) |
| Build type | **VM (bytecode), NOT YYC** — bytecode version **17** |
| Native resolution | 224×144 (window default same), 16×16 grid |
| Project name | `void_stranger` |
| Extensions | 1 — standard YoYo **Steamworks** extension, 233 functions (achievements/stats/cloud). **No other native DLLs.** Pure GML otherwise. |
| Audio | All in external audiogroups: `audiogroup_music` (76 OGG) + `audiogroup_soundeffects` (249 WAV), all 44100 Hz, 294.2 MB total |
| Shaders | 7, all **GLSL_ES** authoritative (directly portable): clamp_white, fade, fade_foggy, fade_mellow, only_one_color, palette, wavy |
| `voidstranger_data.csv` | The game's dialogue/script database (`global.script_grid`), character-substitution obfuscated. Loaded by `csv_to_grid` at game start — the substitution table is in `gml_GlobalScript_csv_to_grid.gml`. Ships as a required loose file. |
| Saves | `ds_map_secure_save/load` — `save.vs`, `settings.vs`, `settings.vslocal`; save-corruption traps documented by Vita port |

## 2. Scale

325 sounds · 2860 sprites (10,422 frames) · 13 tilesets · 4 paths · 246 scripts · 7 shaders ·
14 fonts · **1196 game objects** (1164 with events, 5385 event bindings) · **661 rooms** ·
10,269 code entries · 22,928 variables · 412 functions · 10,450 texture page items ·
26,062 strings · 17 embedded textures.

## 3. Extraction status (this repo, `decompiled/`)

| Artifact | Status | Verification |
|---|---|---|
| `code/CodeEntries/*.gml` | ✅ **10,134 files, 0 decompile failures** (~219k LOC) | 135 "missing" entries audited: child `gml_Script_*` entries compiled inline into parent `gml_GlobalScript_*` files (mapping in `decompiled/code/missing_entries.txt`) |
| `strings/strings.json` | ✅ 26,062 strings lossless | game text accessed via `scrScript(N)` index lookups — the string table IS the localization data |
| `audio/` | ✅ 325/325 (76 ogg + 249 wav) | full decode verification, zero fallbacks |
| `sprites/` | ✅ 10,422 PNGs + per-sprite JSON | pixel dims match TPAG exactly |
| `textures/` | ✅ 17 embedded texture pages | |
| `tilesets/` | ✅ 13/13 PNG+JSON with full tileIds | |
| `fonts/` | ✅ 14/14 PNG+CSV glyphs | incl. Arabic Typesetting — localization spread |
| `shaders/` | ✅ 7/7 GLSL sources | |
| `metadata/` | ✅ 674 JSON files: objects (all events), all 661 rooms (layers/instances/tiles full fidelity), scripts, functions, paths, shaders, extensions, texture groups, audio groups, asset_indices, sprite/background defs, general | tile-matrix shapes verified |

Everything copyrighted is gitignored (`original/`, `decompiled/`); the repo carries tooling + docs only.

## 4. Decompilation quality & caveats

- Community consensus + our inspection: this game "decompiles almost back to source" (VM, no obfuscation, meaningful identifiers survive).
- **`UnknownEnum`**: 466 files, 2,677 occurrences, 27 distinct values. GMS2 erases enum names at compile time; the decompiler synthesizes `UnknownEnum.Value_N` per-file (NOT one shared enum — same value means different things per file). Numeric semantics are always exact; only naming is lost. Needs a manual/assisted mapping pass for genuinely shared enums (player state machine, menu element types).
- **Asset references are raw numeric indices** in decompiled GML where assigned to variables (measured: ~1,921 sprite-ish + 79 sound-ish numeric assignments across 565 files; direct call sites like `instance_create_depth(..., 42)` — 84, `sprite_index = N` — 22 — are rarer). Verified indices resolve correctly against `metadata/asset_indices.json` (107 → `snd_push` ✓). A name-resolution pass can rewrite these for readability but must be conservative (false positives like `music_track_position_previous = 0` exist) and reversible — indices are load-bearing in data-driven lookups.
- **Unrecoverable by nature**: comments, formatting, macros (`#macro` — inlined), enum names, original asset folder structure, local var names in some cases (mostly preserved in GMS2.3+ bytecode), creation-order fine structure (some of it), import-time settings.
- Texture page item 0 on Texture 0 is GameMaker's internal default — the only unowned TPAG entry; everything else fully owned-mapped.

## 5. Engine/runtime surface area (for the recompile)

From modding-community trenches (vsaarch64, Vita port, Butterscotch fork, Endless Void):

- Runner builtins beyond the common core: `ds_map_secure_save/load`, `audio_group_stop_all/set_gain`, `texture_prefetch`, `sprite_prefetch`, `display_reset`+vsync, `window_get_x/y`, `window_set_position`, `display_get_width/height`, ds_grid/ds_list edge cases, `game_end` behavior. (GlitchedCode's Butterscotch `+void_stranger` fork commits are an exact enumeration.)
- **Perf-sensitive**: rapid palette shader updates per-frame, surface-heavy rendering, late-game object spawn spikes.
- Music loop-point handling in OGG streaming is a fidelity trap on reimplemented runners.
- Steam coupling is trivial: achievements/stats only, no DRM reliance (itch build proves it). An offline SteamAPI shim already exists in the maclauncher project for exactly this use case.

## 6. Ecosystem assets we can reuse

- **skirlez/void-stranger-endless-void** — full hand-built .yyp project + `copy-game-assets.csx` asset-extraction scripts + level format docs (the game's room/level format is fully understood).
- **skirlez/g3man** — GameMaker Mod Manager (UTMT/Underanalyzer-based) — the merge/patch framework VS mods use.
- **SplitGM v0.5.1.0** (sonicFanTech, GPL-3, .NET 10) — the ONLY automated data.win→.yyp exporter (experimental, Windows GUI but built on UndertaleModLib which is cross-platform; its export+repair pipeline is portable code).
- **gmrunner** — clean-room C VM reimplementation, macOS-arm64-native buildable, `--check`/`--smoke` differential harness.
- **Butterscotch** (+ GlitchedCode `+void_stranger` fork) — C runner reimplementation; fork already plays VS to floor 182.
- **maclauncher** — downloads official YoYo macOS arm64 runners (`igor_osx-arm64.zip`) from YoYo's public feeds, runs arbitrary data.win natively, includes offline SteamAPI shim.
- **GiAnMMV/Void-Stranger-International** — translation framework with full EN string dumps (cross-check for our strings.json).
- voidstranger.miraheze.org wiki — save format byte-by-byte.

## 7. Open questions

1. Exact enum semantics (UnknownEnum mapping) — manual pass, file-by-file.
2. ~~`voidstranger_data.csv` obfuscation~~ — RESOLVED AND FULLY DECODED: two-layer encoding — (a) 82-entry monoalphabetic substitution (table embedded in `csv_to_grid`), (b) per-cell `string_insert(ch, str, 2)` reversal (first char fixed, remainder reversed). Decoded database: `decompiled/script_grid_decoded.csv`, 7,611 rows × 2 columns (ENGLISH, FINNISH). `scrScript(N)` = row N-1, column = `global.language`. This makes localization QoL trivial (add a column), gives every text reference a human-readable resolution target, and provides a verification corpus for any reconstruction.
3. Which post-2023.4 GameMaker version compiles a compatible-enough project for merge/patch workflows (probably irrelevant if we go full IDE rebuild).
4. Whether SplitGM's exporter runs acceptably on our data.win (135 child-code-entry structure, spine-less sprites, no sequences — simpler than most).
