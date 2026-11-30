# Phase 2 — Pixel Verification Spec (SKELETON — execution gated on P1 completion)

Date: 2026-11-30. Status: DESIGN-PINNED, not executing. Depends on P1 for
meaningful frame selection; harness fork ownership must be clear of P1 work.

## Intent

Extend verification beyond state-diff into rendered-output comparison: capture
frames headlessly in butterscotch at pinned frames in both runs (original vs
rebuilt), compare pixel output, catch what state verification cannot — Metal
shader recompilation differences, texture layout/atlas packing visible defects,
blend modes, draw-order regressions.

## Why this is not redundant with F1/F3

- State diff compares logical game state (positions, states, variables) — a
  shader rendering black or a texture atlas misaligned by one pixel leaves
  state identical while the game is visually broken.
- ide_diff compares recompile-vs-donor behaviorally, not visually.
- F1 texture-group byte-exactness proves asset PACKING, not what the GPU does
  with it.

## Design decisions pinned now

1. **Comparison is perceptual-with-tolerance, never byte-exact.** GPU rasterization
   is not bit-deterministic even same-machine across processes in the general
   case (floating point, driver scheduling) — BUT both runs execute the same
   harness binary on the same GPU back-to-back, so divergence tolerance should
   be small. Calibration is an early spike: capture the SAME data.win twice,
   measure self-divergence; tolerance = small multiple of observed self-noise.
2. **Capture mechanism decision deferred to spike** — candidates: (a) readback
   of the harness framebuffer after present at pinned frames (inside the fork),
   (b) render-to-texture tee, (c) OS-level screenshot (rejected: window
   management flakiness, scaling). (a) is the expected winner; spike verifies.
3. **Frame selection derives from P1's final suite** — pinned capture frames at
   moments of maximal visual diversity: mid-battle (draw-heavy), glass floors
   (transparency/blend), textbox rendering (font atlas), shader-using content
   (identify which game objects use the 7 shaders — grep tree/gml for
   shader_set). A coverage matrix of visual features must be built before
   pinning.
4. **Harness determinism requirement**: capture must be frame-exact — the
   harness playback loop already is (input-per-frame determinism proven F3).
   Rendering must be forced vsync-off/fixed-step in the harness if it isn't
   already — CHECK the fork's frame pacing before designing further.
5. **Non-goal**: verifying the REAL GameMaker runner's rendering (the .app).
   Butterscotch is a reimplementation of GM's renderer — pixel-verification
   there proves asset/semantic correctness, not the Metal pipeline of the
   actual build. If .app-level pixel verification is wanted later, that's a
   separate screencapture-based design with much larger tolerance — explicit
   future option, not this phase.

## Open questions — status

- ~~Does butterscotch render during playback?~~ RESOLVED 2026-11-30 (read-only
  source verification): YES — loop.c:894 explicitly "headless mode keeps
  rendering active (hidden window + normal renderer)"; playback runs the full
  draw path (Runner_drawPre/Views/Post/GUI, loop.c:1368-1384). gl_renderer.c
  has exactly one glReadPixels already. Frame pacing is fixed-step
  (targetFrameTime = 1s/(gameSpeed×speed), sleepUntil — loop.c:1506-1508) —
  deterministic frame indexing is guaranteed.
- Capture design therefore: hook the end-of-frame point after Runner_drawGUI
  inside the fork, glReadPixels the framebuffer at pinned frames, write PNGs.
  The existing single glReadPixels usage is the precedent for format handling.
- Shader coverage: which of the 7 shaders are actually exercised by suite
  content? May motivate adding a shader-heavy room to the suite (P1 amendment).
  UNRESOLVED — execution-time investigation.
- Diff corpus storage: pinned baseline PNGs — DECIDED: gitignored out/ with
  content-hash manifest committed; regenerate-on-demand.

## Execution outline (when P1 lands)

S1. Spike: rasterization reality + capture mechanism + self-divergence calibration.
S2. Visual-feature coverage matrix from suite contents; pin capture frames.
S3. Harness capture implementation + PNG dump.
S4. Compare tool + tolerance + integration into differential gate.
S5. Tamper test: deliberately corrupt a texture/shader, prove the gate fires.
