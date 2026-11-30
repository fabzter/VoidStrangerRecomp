# Phase 4 — Multiplatform Readiness Spec

Date: 2026-11-29. Status: DRAFT → executing (approach ratified in master plan;
audit complete at out/platform-audit.md — this spec operationalizes it).

## Intent

Make yypgen generation platform-clean: Windows+Linux options generated correctly,
macOS assumptions isolated behind a platform layer, host-free validation suite
proving generated-project well-formedness per platform — so a future cross-platform
compile is a host-access question, not an engineering project.

## Non-goals (explicit)

- NO actual Windows/Linux compiles (no hosts — phase 5)
- NO VM/YYC exploration (VM runtime only, matching mac pipeline)
- NO changes to content-layer injectors (verified platform-free by audit §1.4)
- NO behavioral changes to the existing mac pipeline output — byte-identical
  generation for the mac target is the regression contract

## Scope (from audit, prioritized)

### Workstream A — platforms/ module family

1. `tools/yypgen/platforms/__init__.py` — registry mapping platform name →
   options emitter + compile backend module.
2. Move `options_mac.py` → `platforms/options_mac.py` verbatim (import shim at
   old path for compat or update all callers — pick one, no duplicate logic).
3. `platforms/options_windows.py` — rv2.0 emitter, exact key set/order per audit
   §2.2 evidence. Values: display_name "Void Stranger", version 1.1.3.0,
   texture_page 2048x2048, save_location 0, executable_name ${project_name}.
   Company/copyright: extract from donor VoidStranger.exe version resource if
   trivially readable; otherwise "System Erasure" (developer name, verifiable
   from any store page) — decision recorded either way.
4. `platforms/options_linux.py` — rv2.0 emitter per audit §2.2.
5. `platforms/assets.py` — icon/splash synthesis:
   - Windows .ico: pure-python ICO writer (PNG-in-ICO format), sourced from
     original exe icon extraction if feasible in-scope, else original/splash.png
     downscale, else generated placeholder. Decision: TRY exe extraction first
     (it is the game's real icon; repo-legality is fine since it's generated at
     build time from the user's own donor copy, never committed).
   - Linux 64.png + mac icons/1024.png + splash assets: same source, resized.
   - NOTE: mac currently silently relies on compiler fallback (audit G4) — after
     this workstream mac gets real assets too. This CHANGES mac compile output
     cosmetically (icon/splash in .app) — behavioral verification gates
     (boot/diff) unaffected, but the change must be flagged in the commit and
     re-verified end-to-end.
6. `generate.build(outdir, platforms=("mac",))` — platform parameter, default
   preserves today's behavior. `--platform all` emits everything (coexistence
   is legal per audit §2.3).

### Workstream B — compile backend seam

7. `igor.py`: extract per-OS backend strategy {igor_binary, user_dir,
   licence_file, token_dirs, command_tail, artifact_resolver}. macOS backend =
   today's behavior verbatim. Windows/Linux backends implemented BEST-EFFORT
   with explicit PROBE-REQUIRED markers on unknowns (licence file shape, token
   contract, runner comm names) — they are documentation-bearing code, expected
   to be corrected in one pass when first real host session happens (phase 5).
8. `package.py` per-platform collect: macOS codesign+collect (today); windows/
   linux collect-only stubs with PROBE markers.
9. `bootcheck.py`: NO changes beyond documenting which seams need per-platform
   implementations — they are already injectable (audit §1.4).

### Workstream C — host-free validation suite

10. `tools/tests/test_yypgen_platforms.py` implementing audit §5 table:
    schema-shape per platform, no-mac-paths whitelist lint, macro cross-reference
    lint (catches today's silent missing-icons gap), display/version coherence,
    backend argv construction, generation determinism, scaffold-invariant pin.
11. Wire into whatever test runner the repo already uses (check tools/tests
    conventions first — pytest if already present).

## Binding constraints

- mac generation byte-identical EXCEPT the deliberate icon/splash asset addition
  (workstream A5) — proven by determinism test + a before/after generation diff
  captured as evidence.
- Windows/Linux rv2.0 key sets MUST match audit-pinned reference evidence exactly —
  the 2024.14 project reader is %Name-strict (audit §2.2).
- No copyrighted content committed: synthesized icons derive from donor at build
  time or are generated placeholders; nothing extracted from the donor lands in git.
- bootcheck/ide_diff/differential gates stay green on mac throughout — the suite
  runs after workstream A+B land.

## Acceptance

- `build_app.py --platform all` produces a yyp/ containing mac+windows+linux
  options, all validation tests green.
- mac compile+boot+differential+ide_diff all PASS after the refactor.
- docs/yypgen.md updated: platform architecture, probe-required unknowns list,
  phase-5 runbook sketch.
