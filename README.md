# VoidStrangerRecomp

Decompilation and native macOS recompilation of Void Stranger (legally owned Steam copy).

- `original/` — pristine game files copied from the Steam install (gitignored, copyrighted).
  Provenance hashes in `original/SHA256SUMS.txt`.
- `decompiled/` — extracted/decompiled artifacts (gitignored, derived from copyrighted data).
- `tools/utmt/` — UndertaleModTool CLI extraction scripts (.csx).
- `docs/` — analysis, design, and reconstruction documentation.

## Facts established 2026-11-27

- Engine: GameMaker Studio 2, **VM build (not YYC)**, bytecode version 17.
- `data.win` contents: 325 sounds, 2860 sprites, 13 backgrounds, 4 paths, 246 scripts,
  7 shaders, 14 fonts, 1196 game objects, 661 rooms, 1 extension,
  10269 code entries, 22928 variables, 412 functions, 10450 texture page items,
  26062 strings, 17 embedded textures, 0 embedded audio (all audio in audiogroup1/2.dat).
- Project name inside data.win: `void_stranger`.
