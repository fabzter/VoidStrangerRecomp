# Spike results — recompilation architecture feasibility (2026-11-27)

Three parallel feasibility spikes, all completed. Artifacts in gitignored `spikes/`.
Full original reports embedded in session; this is the consolidated verdict.

## Spike 1 — SplitGM data.win→.yyp reconstruction: **WORKS ON macOS, ~60% complete scaffold**

- `SplitGM.Core` (net10.0, no Windows deps) builds clean on macOS arm64; driven headless via a
  100-line console harness (`spikes/splitgm-harness/`). GUI is WPF/Windows-only and irrelevant.
- Ran against our data.win in **12m35s** (GML decompile of all 10,134 entries: 4 seconds).
- **Perfect fidelity**: objects 1196/1196 (all events correct), rooms 661/661 (instances +
  creation order validated), sprites 2860/2860 (real PNG pixels), sounds 325/325, scripts 111/111
  root assets (correct — the 135 missing SCRT entries are child functions inline in parents,
  matching our own audit), paths 4/4. **0 GML decompile failures, 0 broken references,
  0 unresolved functions, 0 balance errors.**
- **Missing**: tilesets (13), fonts (14), shaders (7), the Steamworks extension — exported only as
  `.splitgmproj` fallback metadata — and **room TILE layers are not reconstructed** (661/661 rooms
  hit `ROOM_LAYER_FALLBACK`; tile data survives in the intermediate JSON, not as editable layers).
- The 134 validation errors are a macOS/Windows filename-sanitization divergence in fallback
  metadata files, not real data loss.
- Verdict: viable fast scaffold generator; the missing 40% is exactly the part we already extract
  losslessly in `decompiled/` — the pipeline gap is writing .yy assets + tile layers, which is
  custom tooling we'd have to build either way.

## Spike 2 — clean-room runtimes: **BOTH RUN ACTUAL GAMEPLAY, ZERO ERRORS**

### gmrunner v0.3.1
- Builds clean in 10s (cmake + brew sdl2-compat, nothing to install).
- `--check`: all 277 engine functions the game calls are implemented.
- **`--smoke` full 661-room tour: 0 errors, 0 crashes, 119,880 steps in 241s.** 494 successful
  player spawns, music playing, saves written, pixel-perfect room screenshots.
- Caveat: interactive (non-smoke) loop oddly slow headless — uninvestigated, not correctness.

### Butterscotch + GlitchedCode `+void_stranger` fork (19 commits ahead of main — REQUIRED)
- Builds clean in ~7s. Fork implements all 412 referenced functions (upstream main lacks 23,
  incl. load-bearing `ds_map_secure_save/load`, `texture_prefetch`, `display_reset` — the fork's
  commits are the exact proven enumeration of VS's runtime surface).
- Input-playback proof: title → language select → menu → **rm_00 → rm_0019 sequential sweep,
  21 room transitions, enemies acting, falls counting, music, valid saves — zero errors**.
  All 7 GLSL shaders compile.
- Headless 300-700fps with full `--dump-frame-json` state dumps — ideal differential oracle.

### Cross-cutting
- No $HOME pollution (contained save dirs). Menu-driven natural boot unproven in both — for
  game-logic reasons (quirky inputbar), not runtime gaps; workaround = debug room-skip/save forge.
- Verdict: **the runtime-reimplementation risk — the historical killer of this kind of project —
  is already retired by the community.** Both runners viable as harnesses; Butterscotch-fork is
  the better differential oracle, gmrunner the better room-sweep smoke rig.

## Spike 3 — official YoYo runner oracle: **pipeline solved, one host-compat blocker**

- Download source fully documented: YoYo's public RSS feeds (`gms.yoyogames.com/Zeus-Runtime.rss`);
  exact runtime 2023.4.0.113 available; zips are filename-keyed ZipCrypto — decoder ported
  (`spikes/tools/yoyo_zipdec`), DMG extracted, universal x86_64+arm64 `Mac_Runner` inside.
- macOS 26 host problems solved: revoked YoYo cert (kernel SIGKILL) → ad-hoc re-sign of a
  file-copied bundle; extension loading reverse-engineered (Itanium-mangled YYRunnerInterface ABI)
  → **working Steamworks_x64.dylib no-op shim built** (233 stubs; proven initializing in the log).
- **Remaining blocker**: process terminates at first GPU work — macOS 26's GL-on-Metal layer dies
  compiling the 2023-era runner's `#version 120` shaders. Untested escape hatches: newer 2024.13.x
  runtime (same feed, accepts bytecode 17), `open`-launched execution, pixel-format forcing.
- Verdict: worthwhile cheap follow-up, NOT blocking — gmrunner/Butterscotch are better automatable
  oracles anyway; the official runner is only needed for final visual/audio fidelity comparison.
  Licensing: fine for local personal testing; **runner binary must never be committed/shipped**.

## Consolidated architecture assessment

| Path | Feasibility evidence | Remaining work | Modding UX |
|---|---|---|---|
| **A: .yyp → GameMaker IDE** | SplitGM produces 60% scaffold headless on macOS; missing pieces = tilesets/fonts/shaders/tile-layers/extension, all already extracted losslessly by us | Build .yy/tile-layer injection tooling + GM install + iterative repair. Largest custom-tooling cost, but bounded and de-risked | Real IDE: visual rooms, debugger, compile-to-native-arm64 (incl. YYC) |
| **B: source tree → rebuild data.win → clean-room runtime** | gmrunner/Butterscotch already run the game end-to-end zero-error TODAY | Source-tree format + rebuild pipeline (UTMT project system or custom), fidelity fixes for future QoL changes | Text files + CLI rebuild; no visual editor |
| **C: official runner oracle** | Boot pipeline solved; GPU blocker on macOS 26 | Small follow-up to boot | n/a — reference only, never shippable |

Key insight: A and B share 90% of their infrastructure (the editable source tree + asset
injection). The real fork in the road is the *final compiler/runtime*: YoYo's IDE vs clean-room.
