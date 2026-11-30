# yypgen — the GameMaker IDE pipeline (modder-facing workflow)

Date: 2026-11-28. Status: **operational, end-to-end verified** — the generated
project compiles headless into a signed, boot-verified native arm64
`Void Stranger.app` whose game logic is behaviorally identical to the original
(see the verification inventory below).

`tools/yypgen/` turns the canonical `tree/` into a complete GameMaker project
(`yyp/`), drives the Igor headless compile, packages the `.app`, and verifies
the boot. It is the second consumer of the tree next to `vstool rebuild`
(donor+patch data.win modding — see `docs/verification-loop.md`); the tree is
the product, neither compiler is the source of truth.

## The workflow

```
edit tree/  →  differential gate  →  yypgen build_app  →  bootcheck  →  ide_diff
```

### Step 0 — edit the tree

Everything editable lives in `tree/` (layout + edit contract:
`docs/tree-format.md`). Typical modding targets: `tree/gml/<entry>.gml` (game
logic, enum-canonicalized — see below), `tree/rooms/<name>.json` (full layer
data incl. tiles and instances), sprite frames, `tree/textdb/` csvs.

### Step 1 — the data.win gate (pre-flight regression check)

```bash
tools/verify/differential.sh
```

The same permanent gate as always: rebuilds the donor+patch data.win from the
tree and proves behavioral identity against the original (`docs/verification-loop.md`).
**Run this first.** A tree edit that breaks the rebuild path would break the
yyp path too, and the gate is far cheaper than an Igor compile.

### Step 2 — generate + compile + package (one command)

```bash
python3 tools/yypgen/build_app.py --work out/igor-myrun
```

Chains three stages, each of which can also run standalone:

1. **`generate.build()`** — regenerates `yyp/` from the frozen SplitGM scaffold
   + the canonical tree: copies the scaffold (never mutates it), overwrites all
   GML with tree content (objects/scripts/room-CC/instance-CC, exact mapping in
   `generate.py`'s docstring), synthesizes the `enum_decls` script resource,
   regenerates every room's layer array from `tree/rooms/*.json` (tile layers
   RLE-encoded, instance layers incl. empty ones, background layers,
   `instanceCreationOrder` from `tree/roomcreationorder.json`), injects tilesets
   + backing sprites, fonts (incl. kerning from `tree/fontkerning.json`),
   shaders, the steam extension stub, `options/mac/options_mac.yy`, and the
   csv included file. Anything it cannot map lands in
   `yyp/yypgen-mapping-report.json`'s `unmapped` list — loudly, never silently.
2. **Igor compile** — headless IDE compile+package (`igor.py`). The verdict is
   the LOG, not the exit code (see gotchas below): success requires the
   `collapsing enums` + `SUCCESSFUL LOAD AND LINK` markers, zero GML errors,
   zero other errors, and the artifact on disk.
3. **Packaging** (`package.py`) — ad-hoc re-sign (`codesign --force --deep --sign -`)
   + collect the `.app` from `~/gamemakerstudio2/GM_MAC/<name>/`.

Writes `<work>/build-report.json`; exit 0 = green compile AND signed artifact.
`--skip-generate` reuses the existing `yyp/` (only for iterating on compile
issues — normally regeneration is deterministic and cheap relative to a compile).

### Step 3 — boot verification

```bash
python3 tools/yypgen/bootcheck.py ~/gamemakerstudio2/GM_MAC/void_stranger/"Void Stranger.app" --out out/igor-myrun/boot
```

Launches the app with `-debugoutput`, parses the runner log, kills exactly the
new `Mac_Runner` pids. **PASS** = `Run_Start` + `Entering main loop` + zero
all-caps `ERROR` lines + runner process alive through the observation window.
Failure classes: `csv-missing`, `crash-before-start`, `runtime-GML-error`
(details in `bootcheck.py`'s docstring — the machine-local gotchas encoded there
are load-bearing, read it before debugging a boot).

### Step 4 — behavioral diff of the IDE artifact

```bash
tools/verify/ide_diff.sh
```

Extracts `game.ios` out of the compiled artifact (verbatim, sha256 chain of
custody) and runs the same playback-diff comparison as the data.win gate,
original-vs-IDE-artifact. See `docs/verification-loop.md` §ide-diff for what it
proves and its known blind spots.

## Verification inventory — what the green chain means (2026-11-28)

Every link verified live against the compiled artifact. This is what "TOTAL PASS"
claims per dimension, so future readers know exactly what is and isn't proven:

| Dimension | Result | What it means |
|---|---|---|
| Room structure | **661/661 exact** | every room's layer array (type/name/depth sequence), instance layers, tile layers, background layers semantically identical original-vs-compiled (decoded equality — byte equality is impossible-by-construction across compiler generations) |
| Instances | **40243/40243 exact** | every instance id/object/position/creation-code wiring, 5249/5249 instance layers |
| Instance creation order | **661/661 exact** | the flat serialized GameObjects order — proven load-bearing cross-layer (the boot-killing `obj_inventory`-before-`obj_game` defect); `instanceCreationOrder` in the .yy is respected verbatim by the compiler (probe-proven) |
| Tile data | **1307/1307 layers exact** | decoded tile grids identical per room+layer; 13/13 tileset blobs exact |
| Fonts | **14/14, 3030/3030 glyphs exact** | glyph metrics byte-equal in the FONT chunk incl. ascender offsets; FONT chunk order identity; `fnt_times` 79/79 kerning pairs exact (multiset + per-glyph), other 13 fonts zero-kerning donor-exact |
| Shaders | **7/7 byte-identical** | shader source text in the artifact identical to the original's (LF-normalized) |
| Enum resolution | **bytecode-proven** | script-declared enums resolve and constant-fold; 0 unresolved exact-enum reads corpus-wide (UTMT probe, not log inference — compile success alone is never evidence: dropped scripts fail silently) |
| Boot | **PASS** | Run_Start → Entering main loop, zero ERROR lines, runner alive |
| Behavioral playback | **PASS with caveats** (11/12 dimensions) | room sequence, runtime errors, frame counts, save structure/content, settings — all identical over the 5800-frame suite. The frame-dump dimension's divergences are root-caused: (a) instance `depth` reads = **butterscotch harness artifact** (upstream 2024.14 depth gate, draw-order only, no logic impact), (b) menu scroll-width = a cross-generation butterscotch FONT **measurement artifact** on the 2024.14 blob — re-analyzed in T10 after the kerning restoration (79/79 pairs exact) left the widths byte-identical: the scroll strings measure in zero-kerning bitmap fonts, so kerning was never involved; the runner measures the newer-serialization blob differently upstream. Display-only, zero game-logic impact; the artifact's font data is independently verified correct by the UTMT comparator |
| Steam | **stubbed inert** | 10/10 corpus steam symbols covered; 4 queries return false, 5 actions void — zero success-returning stubs |

- **Runtime pin matters: `.256` not `.255`.** Runtime 2024.14.2.255 has a
  macOS gamepad-axis normalization bug (YoYoGames/GameMaker-Bugs#13286):
  stick axes report unsigned 0-1 centered at 0.5. This game's deadzone logic
  reads the phantom 0.5,0.5 as a permanent southeast deflection, saturating
  the down/right input counters so both directions go dead even for the
  keyboard. Do not repin backwards.

## Gotchas the pipeline absorbs (and you should know)

1. **Igor exit code 1 is normal.** The final pscp copy-back crashes Igor AFTER
   the `.app` is complete. `compile_report.rc` is 1 even on a fully successful
   run — `build-report.json`'s `success` key is the verdict.
2. **Ad-hoc re-sign is mandatory.** Blank signing identity makes Igor *strip*
   the signature, which invalidates the mutated bundle (`NSCocoaErrorDomain 256`
   on open). `package.py` re-signs; never skip it.
3. **The `yyp/` directory is shared mutable state.** The compile reads from it
   while several test suites regenerate it. **Never run
   `test_yypgen_enumreg.py`, `test_yypgen_scaffold.py`, `test_yypgen_tiles.py`,
   or `test_yypgen_assets2.py` concurrently with a pipeline compile** — all four
   call `generate.build(outdir=yyp)` in place and will corrupt an in-flight
   compile (or get corrupted by one). Run them *before* kicking off a build.
4. **Script registration consistency is load-bearing.** A script asset whose
   directory basename, file basename, internal .yy `%Name`, `.yyp resources[]`
   name, and `resource_order` entry are not all the same string is **silently
   dropped** by the asset compiler — zero errors, zero warnings, the asset simply
   vanishes from the artifact and every enum it declares silently degrades to
   `push.v builtin.<enumname>` reads (experiment-proven, `out/igor-t7enum/`).
   `test_yypgen_enumreg.py` guards the generation side; if you hand-edit `yyp/`,
   keep all five consistent.
5. **Enums are compile-time only in GMS2.** They exist nowhere in the compiled
   bytecode — resolution happens at compile time. In the IDE project, enum
   declarations are project-scoped: one canonical `enum_decls` script resource
   declares every family with explicit integer values, every corpus file
   references the semantic members, and there are no per-file inline duplicates
   (they are compile-fatal: `enum "X" has already been defined`). In the
   *vstool data.win rebuild path* the same canonical declarations are prepended
   to every entry at compile time instead (UndertaleModLib compiles entries in
   isolation). Both consume `tree/gml/gml_GlobalScript_enum_decls.gml` — never
   edit it directly; it is written by `tools/yypgen/enums.py`'s render (drift
   guard in the test suite).
6. **The anti-automation token writes into the shared user TMPDIR.**
   `__YYGMS2__` is refreshed before every compile in both the `--temp` dir and
   the real user temp dir. Concurrent GameMaker compiles on the same machine
   (including other users' pipelines) can invalidate each other's token
   mid-window — compile serially. (Known limitation: the shared-TMPDIR token is
   mutable global state; tolerated because compiles here are never concurrent.)
7. **Bash-watchdog host pathology.** On this workstation, long-running bash
   pipelines die to a CPU watchdog (exit 137) — `build_app.py` and
   `ide_diff.sh` are designed to survive it via detached spawns, but if you
   drive them programmatically use the detached/poll pattern; do not run the
   full compile inside a 30s-limited eval cell.

## Known limitations (documented, not yet fixed)

- ~~Texture groups~~ **restored 2026-11-29** (`texgroups.py`): all 12 authored
  groups re-synthesized in the .yyp from `tree/project.json` + per-sprite
  `textureGroup` metadata; compiled TGIN comparison vs original PASS — 12/12
  groups, 2887/2887 asset memberships, per-group page counts and chunk order
  exact; boot log free of `texture_prefetch` warnings. Note: the 2024.14
  compiler serializes TGIN group names lowercase where the donor-era compiler
  preserved authored casing — comparisons must normalize case.
- ~~Butterscotch depth divergence~~ **fixed 2026-11-29**: the `04425ce`
  >= 2024.14 gate in `spikes/butterscotch-vs/src/runner.c` `initRoom` was
  removed — layer depth/membership assignment now applies to all GMS2 blobs
  (manual semantics are generation-independent). The scroll-width divergences
  turned out downstream of the depth bug and died with it. End-to-end playback
  verdict: **PASS with zero masks** (was 35), including byte-identical
  end-of-suite dumps. The fix lives on branch `vs-harness` in
  `spikes/butterscotch-vs` (`VSHARNESS-NOTES.md` in that repo is the rebase
  contract: any upstream rebase must re-verify the gate stays removed — the
  differential gate's harness-mask count is the tripwire).
- **Creation-order enrichment ImportError fallback** (`tiles.py`): if
  `treebuilder.enrich_creation_order` cannot be imported, generation silently
  degrades to flat-layer order (the pre-fix, boot-killing behavior),
  distinguishable from a legitimately absent table only by the mapping-report
  string. If you refactor treebuilder, check
  `yypgen-mapping-report.json`'s `creation_order_source` after generating.
- ~~Compiled audiogroups are uncompressed repacks~~ **fixed 2026-11-30**
  (`sounds.py`, phase 3): the scaffold's blanket conversion config
  (compression 0 / channelFormat 0 on every sound) is now overwritten from
  tree truth per asset — compressed bit from the donor SOND flags,
  channelFormat/sampleRate from the source's actual attributes. Verified on
  the compile probe: `audiogroup_music.dat` shrinks 1264MB -> 167MB
  (byte-identical to the donor's verbatim-ogg repack — the manual's
  "already OGG + Automatic conversion = copied over" semantics), stereo sfx
  payloads copy verbatim instead of being downmixed to mono, and the
  compiled SOND flags match the donor's exactly (102 music / 101 sfx). The
  asset-level audio gate (`docs/verification-loop.md` §audio) proves all
  325 payloads byte-equal against tree sources on both rebuild paths; the
  only residual divergence is the vestigial SOND file string on compressed
  music (`<name>.ogg` compiled vs `<name>.wav` donor — the dev's original
  wav sources are unrecoverable provenance metadata, documented waiver).
- **`test_compile_feasibility.py` rc=2 in the worktree** — pre-existing
  environmental harness error (missing spike artifacts in the worktree layout),
  unrelated to yypgen; documented, not a regression.


## Platform architecture (phase 4, 2026-11-30)

Generation is split into a platform-free content layer and a platform layer:

```
generate.build(outdir, platforms=("mac",), donor_dir=None)
  ├── content layer (platform-free): scaffold copy, GML overwrite, enum_decls,
  │   csv, fonts, shaders, steamstub, tiles, texgroups
  └── platform layer: platforms.emit_options() + platforms/assets.synthesize()
```

- `tools/yypgen/platforms/` — options emitters per target. windows/linux key
  sets are rv2.0 pinned from compile-proven reference projects (the 2024.14
  project reader is %Name-strict; rv1.x shapes are rejected). Multiple
  platforms' options coexist in one project by directory convention;
  `--platform all` emits everything.
- `platforms/assets.py` — icon/splash synthesis at build time from the donor:
  exe RT_ICON extraction (pure-python PE walk; PNG entries direct, DIB entries
  BMP-wrapped for PIL), splash.png passthrough, synthetic windows installer
  assets. Nothing extracted is committed — all derived per-build. Fallback is
  generated placeholders + a log line, never silent (the pre-P4 mac compile
  silently relied on compiler default fallbacks — audit G4).
- `igor.py` backend seam — `get_backend(name)`: macOS backend is the
  spike-verified status quo byte-identical; WindowsBackend is best-effort
  manual-evidence with PROBE-REQUIRED markers; LinuxBackend is a loud stub
  (the Linux target is remote-shaped: `-- Linux Package` requires
  `/device=<ubuntu target>`).
- `build_app.py --platform {mac,windows,linux}` selects generation+compile+collect
  backend. Non-mac compile paths are structurally wired but unprobed.

### PROBE-REQUIRED unknowns (resolve in the first phase-5 host session)

1. Windows: `%APPDATA%`-family user dir location + licence file format (the
   plist extension is mac-serialization-shaped — probably wrong on Windows).
2. Windows: whether the `__YYGMS2__` anti-automation token contract exists at
   all off-macOS; if yes, which temp dirs. Probe: tokenless compile first.
3. Windows: exact igor bin subdir (hypothesis `bin/igor/windows/x64/Igor.exe`).
4. Windows: artifact install layout (option_windows has no output_dir key —
   resolve from compile-report install_dir, not a hardcoded root).
5. Linux: the `/device=` remote-target contract end-to-end (SSH target config,
   whether local-Docker counts, where the .zip lands).
6. All platforms: runner process comm name for bootcheck pids_fn
   (macOS is `Mac_Runner`); whether `-debugoutput`/`-output` runner flags are
   portable.
7. All platforms: `-r` runner screenshot/input-injection equivalents for the
   playback harness — butterscotch itself is verified tri-platform portable
   (CMake + vendored deps + runner.c #ifdef paths), so the oracle travels.

### Phase-5 runbook sketch (when a Windows/Linux host exists)

1. Install GameMaker IDE on the host, log in once (licence material).
2. Download the pinned runtime (runtime-2024.14.2.256) for the host.
3. Clone repo, copy original/ donor copy in, pip install Pillow.
4. Run the probe battery above; correct the backend module values in-place.
5. `python3 tools/yypgen/build_app.py --platform windows --work <abs>` —
   generation identical everywhere; only compile+collect are host-side.
6. Bootcheck equivalent: implement the injectable seams (launch/pids/kill/
   screencapture) — the log-parse verdict core is platform-free already.
7. Playback verification: build butterscotch on the host (CMake), run
   differential.sh + the suite — machinery is portable per the audit.

## Test suites

| Suite | Covers |
|---|---|
| `test_yypgen_scaffold.py` | scaffold copy, GML overwrite mapping, csv, options, enum_decls registration shape |
| `test_yypgen_enumreg.py` | script registration consistency census (the silent-drop guard) — **regenerates yyp/** |
| `test_yypgen_tiles.py` | RLE codec, tileset synthesis, room layer regeneration, backing-sprite pixel round-trip — **regenerates yyp/** |
| `test_yypgen_assets2.py` | fonts (glyph-exact + kerning), shaders, steam stub — **regenerates yyp/** |
| `test_yypgen_enums.py` | enum canonicalization unit logic |
| `test_enum_canon_corpus.py` | corpus-wide enum census, residue confinement, decls-file drift guard |
| `test_yypgen_igor.py` | token math, log parser, compile driver contract (fixture compiles) |
| `test_yypgen_platforms.py` | platform options schema shapes, host-path lint, macro crossrefs, backend argv, generation determinism — regenerates yyp/ in temp dirs (~80s) |
| `test_yypgen_bootcheck.py` | boot log parsing, classification, verdict logic, orchestration fakes |
| `test_ide_diff.py` | extraction + result-schema contract |
| `test_verification_gate.py`, `test_rebuild_*.py`, `test_enrichment.py`, `test_tree_*.py` | the data.win-path suites (unchanged, must stay green) |

## Verified generation defects — case file (2026-11-30)

Three silent defects were found and fixed by behavioral+pixel differential
verification of the IDE-compiled artifact. None produce compile diagnostics.
Record kept because the failure classes generalize to any regeneration pipeline.

1. **collisionKind inversion** (fix commit 7b0fd00): data.win SepMasks and .yy
   collisionKind number Rectangle/Precise inversely. Naive pass-through compiled
   all sprites precise → transparent collision carriers got empty masks →
   invisible walls non-colliding. Found via a death the donor never suffers in
   rm_0061 under identical inputs.
2. **interpolate_pixels regression** (fix 26c6e4e): platform options emitted the
   IDE default bilinear(true); donor is nearest-neighbor(false), evidenced by
   the compiled-output flag presence (UTMT GeneralInfo) and pixel gradients.
3. **output_tileset.png requirement** (fix a597bcc): GMAssetCompiler.dll binds
   BGND textures only when a literal output_tileset.png (border-inclusive padded
   sheet) exists per tileset dir — undocumented, found by decompiling the
   compiler. Absent → all backgrounds compile tpagOffset=0, tile layers draw
   nothing while sprites render fine. The emitted sheet is the extraction sheet
   byte-layout, verified byte-exact against donor tile pages.

Lesson: compile success is never correctness evidence. Only artifact-level
inspection (UTMT read-back, pixel comparison, behavioral replay) proves a
generation correct.
