# VoidStrangerRecomp

**Void Stranger, taken apart and put back together — byte for byte.**

This project decompiles the GameMaker game *Void Stranger* into a fully editable
source tree, and rebuilds it — through the official GameMaker IDE compiler — into
a signed, native arm64 macOS app that is **behaviorally identical to the original
game**. Not "close". Not "mostly". Proven, input-frame by input-frame, across every
room in the game.

If you want to mod Void Stranger, study how a large commercial GameMaker game is
put together, or port it somewhere it was never meant to run — this is the
toolchain.

> **You must own the game.** Nothing copyrighted is in this repository: no game
> assets, no decompiled output, no extracted data. Every number below was produced
> from a legally purchased Steam copy, on the machine that owns it, and stays on
> that machine. The tools are the repo; the game is yours.

---

## What you get

```
edit tree/  →  differential gate  →  yypgen build  →  bootcheck  →  ide_diff
```

One workflow, five stages, each one verifying the last:

| Stage | Command | What it proves |
|---|---|---|
| **Edit** | `tree/` | the canonical editable source — GML, rooms, sprites, fonts, everything |
| **Gate** | `tools/verify/differential.sh` | the tree still rebuilds into a data.win that *behaves* exactly like the original |
| **Build** | `python3 tools/yypgen/build_app.py --work out/igor-myrun` | headless IDE compile → signed `Void Stranger.app` |
| **Boot** | `python3 tools/yypgen/bootcheck.py <path-to.app>` | the artifact launches, reaches the main loop, zero runtime errors |
| **Diff** | `tools/verify/ide_diff.sh --source out/igor-myrun` | the compiled IDE artifact plays identically to the original — verified by replaying real input through both |

## What's proven (measured, not claimed)

The verification harness replays a scripted input suite — floor descents, boulder
pushes, pit digging and filling, enemy patrols, chest looting, death, resurrection,
game over, save-file writes — through the original and the rebuilt artifact side by
side, then diffs full game state frame by frame:

- **661/661 rooms**, **40,243/40,243 instances**, **661/661 creation orders** byte-exact
- **1,307/1,307 tile layers**, **3,030/3,030 glyphs + 79/79 kerning pairs**, **7/7 shaders** byte-exact
- **12/12 texture groups, 2,887/2,887 memberships** exact
- **0/10,280** unresolved enum reads — the decompiled bytecode's anonymous state-machine
  integers were reverse-engineered into six decoded enum families and re-beautified
- Playback comparison: **byte-identical end-state dumps, zero masks** — every earlier
  divergence was hunted down and fixed at its root (two of them were upstream bugs in
  the test harness and the GameMaker runtime itself, not in this pipeline)
- Save files written by original and rebuild: **identical**

The whole end-to-end proof takes about five minutes on an M-series Mac, most of it
the IDE compile.

## What you need

- **A legal copy of Void Stranger** (Steam). Copy the install into `original/` —
  the layout is documented in `docs/verification-loop.md`, and
  `original/SHA256SUMS.txt` pins the expected donor files.
- **GameMaker IDE** (the free tier is enough) with the macOS runtime —
  **2024.14.2.256 or newer**. Runtime `.255` has a macOS gamepad-axis bug
  ([YoYoGames/GameMaker-Bugs#13286](https://github.com/YoYoGames/GameMaker-Bugs/issues/13286))
  that makes this game unplayable — the pipeline is pinned away from it.
- **UTMT CLI v0.9.2.0** at `~/tools/utmt-cli/` — used for extraction and the
  donor+patch rebuild path (details in `tools/README.md`).
- **.NET 10** for `vstool`, python 3 for everything else.
- **The verification harness**: `spikes/butterscotch-vs` is the fork at
  [fabzter/butterscotch-voidstranger-harness](https://github.com/fabzter/butterscotch-voidstranger-harness)
  (branch `vs-harness`) — Butterscotch with the fixes and headless-verification
  instrumentation this pipeline depends on. Clone it into `spikes/butterscotch-vs`
  and build per `docs/verification-loop.md`.
- An arm64 Mac. Windows/Linux users: the tree and the verification gate are
  platform-independent, but the IDE-compile stage targets macOS.

## Layout

```
tree/          the canonical editable source — the product (gitignored: derived game data)
original/      your pristine Steam copy (gitignored: copyrighted)
tools/
  vstool/      .NET rebuild tool — donor+patch data.win builds, compile verification
  treebuilder/ constructs tree/ from decompiled artifacts
  yypgen/      the star of the show: tree → .yyp project → Igor compile → signed .app
  verify/      the differential gates — playback diff, extraction, comparison suites
  utmt/        UndertaleModTool extraction scripts
docs/          everything we learned, written down — start with yypgen.md
```

## The interesting parts (if you're here to read, not to mod)

This project accidentally became a reference implementation for "how do you
actually prove a recompilation correct". Some of what fell out:

- **GameMaker instance creation order is boot-load-bearing** and cross-layer —
  the original authors' interleaving is required for the game to survive its own
  first frame. Flat layer-order rebuilds crash deterministically.
- **Enum resolution failure is silent** — when a script asset's name, path, or
  registration disagrees even slightly, the compiler drops it *with zero errors*
  and every enum degrades to a variable read. 301 of 310 mystery integers in the
  decompiled bytecode turned out to be state-machine enum members; all of them are
  decoded and re-emitted, with a three-way proof the integers didn't change.
- **The compiler transposes font kerning pairs** — emission must pre-transpose,
  or every font renders subtly wrong.
- Two bugs found by this pipeline lived **upstream**: one in the Butterscotch
  runner's depth handling for 2024.14 blobs (fixed in `spikes/butterscotch-vs`,
  branch `vs-harness`), one in GameMaker's own macOS runtime axis normalization.
  The verification chain caught both because it compares behavior, not vibes.

`docs/` has the long versions, with evidence.

## What this is not

- **Not a redistribution.** No game content, ever. The repo is tooling, docs, and
  tests — the game data never leaves your disk.
- **Not an engine reimplementation.** The original GameMaker runtime executes the
  game; this project reconstructs the *project* that compiles into it.
- **Not finished.** Texture-group-aware rendering quirks, deeper playback coverage,
  and non-macOS compile targets are open territory. The verification gate is the
  safety net for all of it.

## License

Tooling and documentation: MIT. The game *Void Stranger* is the property of its
authors — buy it, it's excellent, and it's the reason any of this is worth doing.
