#!/usr/bin/env bash
# differential.sh — the Void Stranger rebuild regression gate.
#
# ONE command proving that tree/ rebuilds into a data.win behaviorally
# identical to the original donor:
#
#   tools/verify/differential.sh
#
# Stages:
#   1. rebuild       vstool rebuild --tree tree/ --donor original/data.win
#   2. playback diff Butterscotch fork input-playback of tools/verify/playback_suite.json
#                    on BOTH original and rebuilt; compares room sequence, errors,
#                    completion, per-room frame counts, end-of-suite full-state
#                    dumps, and the save-write-verify cycle (save.vs INI structure
#                    + cross-run byte comparison with the volatile wall-clock
#                    playtime cell masked)
#   3. smoke         gmrunner --smoke on the rebuilt data.win (661-room tour,
#                    must report 0 errors / 0 unimplemented / 0 crashes)
#   4. oracle        OPTIONAL, non-blocking, informational: boots the rebuilt
#                    data.win on the official 2023.6-generation runner
#                    (spikes/moderngm-test) — input injection on the oracle is
#                    unproven, so this stage never affects the verdict
#
# Exit 0 = PASS (no divergence), 1 = FAIL — either behavioral divergence (diff
# summary printed) or a DEGRADED REBUILD (tree edits dropped/unsupported, named
# per-item from rebuild-report.json before any behavioral stage runs),
# 2 = environment/harness error.
#
# All artifacts land in out/verify/<timestamp>/ — nothing is deleted.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TREE="$REPO/tree"
DONOR="$REPO/original/data.win"
OUTROOT="$REPO/out/verify"
SUITE="$REPO/tools/verify/playback_suite.json"
SKIP_SMOKE=0
SKIP_PLAYBACK=0
SKIP_CHAIN=0
ORACLE=0
STAMP="$(date +%Y%m%d-%H%M%S)"

usage() {
    cat <<EOF
usage: tools/verify/differential.sh [options]

options:
  --tree DIR        canonical tree (default: tree/)
  --donor FILE      donor data.win (default: original/data.win)
  --suite FILE      playback suite (default: tools/verify/playback_suite.json)
  --out DIR         artifact root (default: out/verify)
  --skip-smoke      skip the 661-room gmrunner smoke tour (fast iteration)
  --skip-playback   skip the butterscotch playback comparison
  --skip-chain      skip the multi-boot chain verification (demon-court
                    accusation chain + deathwrite save chain, phase 1.5;
                    runs inside the playback comparison stage)
  --oracle          also run the non-blocking informational official-runner
                    oracle boot (opens a game window briefly)
  -h, --help        this help

exit: 0 PASS, 1 FAIL (behavioral divergence OR degraded rebuild — tree edits
  dropped/unsupported, named from the rebuild report), 2 harness error
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --tree) TREE="$2"; shift 2 ;;
        --donor) DONOR="$2"; shift 2 ;;
        --suite) SUITE="$2"; shift 2 ;;
        --out) OUTROOT="$2"; shift 2 ;;
        --skip-smoke) SKIP_SMOKE=1; shift ;;
        --skip-playback) SKIP_PLAYBACK=1; shift ;;
        --skip-chain) SKIP_CHAIN=1; shift ;;
        --oracle) ORACLE=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "error: unknown option $1" >&2; usage >&2; exit 2 ;;
    esac
done

VSTOOL="$REPO/tools/vstool/bin/Debug/net10.0/vstool"
GMRUNNER="$REPO/spikes/gmrunner/build/gmrunner"
OUT="$OUTROOT/$STAMP"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"   # absolute — playback dumps depend on it
LATEST="$OUTROOT/latest"
ln -sfn "$OUT" "$LATEST"

stage_log() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$OUT/gate.log"; }
SMOKE_PID=""
fail_hard() {
    stage_log "HARNESS ERROR: $*"
    echo "HARNESS ERROR: $*" >&2
    # never orphan a background smoke tour
    [ -n "$SMOKE_PID" ] && kill "$SMOKE_PID" 2>/dev/null || true
    exit 2
}

stage_log "differential gate — artifacts: $OUT"

# ---------- preflight ----------
[ -d "$TREE" ] || fail_hard "tree dir missing: $TREE"
[ -f "$DONOR" ] || fail_hard "donor missing: $DONOR"
[ -f "$SUITE" ] || fail_hard "playback suite missing: $SUITE"
# vstool freshness: build when the binary is missing OR any project source is
# newer than the binary — otherwise iterating on the builder itself leaves the
# gate testing yesterday's vstool (the stale-builder trap). The build is
# CONDITIONAL, never unconditional: this host probabilistically SIGKILLs
# memory-heavy MSBuild processes in windows (documented host pathology), so an
# unconditional build would randomly kill gates whose binary is already fine.
# obj/bin are excluded from the source scan — MSBuild writes generated files
# there during the build itself, which would make every build look stale.
# The build retries through kill windows before declaring failure.
NEEDS_BUILD=0
if [ ! -x "$VSTOOL" ]; then
    NEEDS_BUILD=1
    stage_log "vstool binary missing — building"
elif [ -n "$(find "$REPO/tools/vstool" -path '*/obj' -prune -o -path '*/bin' -prune -o -type f \( -name '*.cs' -o -name '*.csproj' \) -newer "$VSTOOL" -print -quit 2>/dev/null)" ]; then
    NEEDS_BUILD=1
    stage_log "vstool sources newer than binary — rebuilding (stale-builder guard)"
fi
if [ "$NEEDS_BUILD" = 1 ]; then
    BUILD_OK=0
    for attempt in 1 2 3; do
        if (cd "$REPO/tools/vstool" && dotnet build --no-restore -v q > "$OUT/vstool-build.log" 2>&1); then
            BUILD_OK=1
            break
        fi
        stage_log "  vstool build attempt $attempt failed (host SIGKILL pathology — see $OUT/vstool-build.log); retrying"
        sleep 2
    done
    if [ "$BUILD_OK" != 1 ]; then
        fail_hard "vstool build failed after 3 attempts (see $OUT/vstool-build.log)"
    fi
fi
[ -x "$VSTOOL" ] || fail_hard "vstool binary missing after build attempt: $VSTOOL"
if [ "$SKIP_SMOKE" = 0 ] && [ ! -x "$GMRUNNER" ]; then
    fail_hard "gmrunner binary missing: $GMRUNNER (use --skip-smoke to bypass)"
fi

START=$(date +%s)
VERDICT=PASS
SUMMARY=""

# ---------- stage 1: rebuild ----------
# --verify-roundtrip is mandatory here: room representability through the
# write+read serialization cycle is part of the rebuild contract, and the
# report check below hard-fails when the roundtrip section is absent.
stage_log "stage 1/3: rebuild tree/ -> data.win"
T0=$(date +%s)
mkdir -p "$OUT/rebuilt"
REBUILD_RC=0
"$VSTOOL" rebuild --tree "$TREE" --donor "$DONOR" --out "$OUT/rebuilt" --verify-roundtrip \
        > "$OUT/rebuild.log" 2>&1 || REBUILD_RC=$?
if [ "$REBUILD_RC" != 0 ]; then
    stage_log "  REBUILD FAILED (rc=$REBUILD_RC, see $OUT/rebuild.log)"
    echo ""
    echo "=== VERDICT: FAIL (rebuild stage) ==="
    tail -20 "$OUT/rebuild.log" >&2 || true
    exit 1
fi
stage_log "  rebuild rc=0 ($(($(date +%s) - T0))s) — report: $OUT/rebuilt/rebuild-report.json"
[ -f "$OUT/rebuilt/data.win" ] || fail_hard "rebuild produced no data.win"

# The rebuild REPORT is authoritative — the exit code alone proves NOTHING:
# vstool rebuild exits 0 even when entries bytecode-pin, assets error, or
# tree files are missing/unmapped/unsupported. In every one of those cases
# donor bytes ship in the affected slots, the output is behaviorally
# byte-identical to the original, and playback+smoke PASS — the user's edit
# silently does not exist. Parse every degradation surface and fail the gate
# NAMING exactly what dropped, before any behavioral stage runs.
REPORT="$OUT/rebuilt/rebuild-report.json"
set +e
REPORT_PROBLEMS="$(python3 - "$REPORT" <<'GATEPYEOF'
import json
import sys

try:
    rep = json.load(open(sys.argv[1]))
except Exception as ex:
    print(f"report unreadable: {ex}", file=sys.stderr)
    sys.exit(2)

problems = []
for p in rep.get("pinned") or []:
    problems.append(f"pinned: {p.get('entry')} — {str(p.get('error'))[:200]}")
gml = rep.get("gml") or {}
for u in gml.get("unmappedTreeFiles") or []:
    problems.append(f"unmapped tree gml file: {u} (no matching code entry — content cannot land)")
for section, sec in (rep.get("assetDiff") or {}).items():
    sec = sec or {}
    for e in sec.get("errors") or []:
        problems.append(f"assetDiff.{section} error: {str(e)[:200]}")
    for u in sec.get("unmappedTreeFiles") or []:
        problems.append(f"assetDiff.{section} unmapped tree file: {u}")
    for m in sec.get("missingTreeFiles") or []:
        problems.append(f"assetDiff.{section} missing tree file: {m}")
for ud in rep.get("unsupportedDiffs") or []:
    problems.append(f"unsupported edit: {str(ud)[:200]}")
rr = rep.get("roomRoundtripMismatches")
if rr:
    for r in rr:
        problems.append(f"room roundtrip mismatch: {r} (tree room content lost through write+read)")
elif rr is None:
    problems.append("roomRoundtripMismatches absent — rebuild ran WITHOUT --verify-roundtrip; the gate requires it")

for p in problems:
    print(p)
sys.exit(1 if problems else 0)
GATEPYEOF
)"
CHECK_RC=$?
set -e
if [ "$CHECK_RC" = 2 ]; then
    fail_hard "rebuild-report.json missing or malformed after a rc=0 rebuild — the builder's output contract is broken"
fi
if [ "$CHECK_RC" != 0 ]; then
    stage_log "  REBUILD DEGRADED — tree edits dropped or unsupported:"
    echo ""
    echo "=== VERDICT: FAIL (rebuild stage — tree edits did not land; NOT a behavioral-divergence verdict) ==="
    echo "$REPORT_PROBLEMS" >&2
    echo "" >&2
    echo "full report: $REPORT" >&2
    exit 1
fi
stage_log "  rebuild report clean: 0 pinned, 0 asset errors, 0 unmapped/missing tree files, 0 unsupported edits, roundtrip verified"

# ---------- stage 1b: asset-level audio verification (phase 3) ----------
# Byte-level proof that every tree sound asset flows through the donor+patch
# rebuild correctly: SOND membership/order/scalars, audiogroup membership +
# per-index positional ordering, and payload byte equality tree-source vs
# audiogroupN.dat blob. Fast (seconds) and structural — it catches sound
# pipeline regressions the behavioral stages cannot (audio playback is
# non-fatal-absent in the runners; a sound could be silently wrong and every
# behavioral stage would still PASS). The bulk byte comparison is delegated
# to generated bash scripts — the python orchestrator must not deep-read or
# mass-spawn on this host (documented watchdog pathology; same pattern as
# ide_diff.sh stage 1b).
stage_log "stage 1b/3: asset-level audio verification (rebuild path)"
AUDIO_PLAN="$OUT/audio-rebuild"
set +e
python3 "$REPO/tools/verify/compare_audio.py" plan     --mode rebuilt --blob "$OUT/rebuilt/data.win" --dat-dir "$OUT/rebuilt"     --tree "$TREE" --plan-dir "$AUDIO_PLAN"     > "$OUT/audio-plan.log" 2>&1
APLAN_RC=$?
set -e
cat "$OUT/audio-plan.log"
if [ "$APLAN_RC" != 0 ]; then
    fail_hard "audio verification plan stage failed (harness error — see $OUT/audio-plan.log)"
fi
AUDIO_BATCH_FAIL=0
while IFS= read -r ascript; do
    bash "$ascript" > "$ascript.out" 2>&1 || AUDIO_BATCH_FAIL=1
done < <(python3 -c "
import json
plan = json.load(open('$AUDIO_PLAN/plan.json'))
for s in plan['scripts']:
    print(s['script'])
")
if [ "$AUDIO_BATCH_FAIL" != 0 ]; then
    fail_hard "audio compare batch script failed (harness error — incomplete outputs in $AUDIO_PLAN)"
fi
set +e
python3 "$REPO/tools/verify/compare_audio.py" collect     --plan-dir "$AUDIO_PLAN" --json "$OUT/audio-rebuild-result.json"     > "$OUT/audio-collect.log" 2>&1
ACOLLECT_RC=$?
set -e
cat "$OUT/audio-collect.log"
if [ "$ACOLLECT_RC" = 2 ]; then
    fail_hard "audio verification collect stage harness error (see $OUT/audio-collect.log)"
fi
if [ "$ACOLLECT_RC" != 0 ]; then
    VERDICT=FAIL
    SUMMARY="${SUMMARY}AUDIO DIVERGENCE (rebuild path) — see $OUT/audio-rebuild-result.json
"
fi

# ---------- stage 2+3 in parallel: playback diff & smoke ----------
PB_RC=0
SMOKE_RC=0

if [ "$SKIP_SMOKE" = 0 ]; then
    stage_log "stage 3/3: gmrunner --smoke 661-room tour on rebuilt (background, in parallel with playback)"
    (
        mkdir -p "$OUT/smoke-save"
        "$GMRUNNER" "$OUT/rebuilt" --smoke --save-dir "$OUT/smoke-save" \
            > "$OUT/smoke.log" 2>&1
    ) &
    SMOKE_PID=$!
fi

if [ "$SKIP_PLAYBACK" = 0 ]; then
    stage_log "stage 2/3: butterscotch playback comparison original-vs-rebuilt"
    T0=$(date +%s)
    set +e
    CHAIN_ARGS="--chain $REPO/tools/verify/demoncourt_chain.json,$REPO/tools/verify/deathsave_chain.json"
    if [ "$SKIP_CHAIN" = 1 ]; then
        CHAIN_ARGS="--skip-chain"
    fi
    python3 "$REPO/tools/verify/playback_diff.py" \
        --original "$(dirname "$DONOR")" \
        --rebuilt "$OUT/rebuilt" \
        --suite "$SUITE" \
        --out "$OUT/playback" \
        $CHAIN_ARGS \
        > "$OUT/playback-console.log" 2>&1
    PB_RC=$?
    set -e
    stage_log "  playback comparison done in $(($(date +%s) - T0))s, rc=$PB_RC"
    cat "$OUT/playback-console.log"
    if [ "$PB_RC" = 2 ]; then
        fail_hard "playback harness error (see $OUT/playback-console.log)"
    fi
    if [ "$PB_RC" != 0 ]; then
        VERDICT=FAIL
        SUMMARY="${SUMMARY}PLAYBACK DIVERGENCE — see $OUT/playback/playback-diff-result.json
"
    fi
    # --- additive chain stage report (phase 1.5 WS1): the multi-boot demon-court
    # chain runs INSIDE playback_diff (additive stage after the single-run
    # comparison). The verdict is already folded into PB_RC; this block only
    # surfaces the per-boot evidence into the gate log. A failure here is never
    # silent: playback-diff-result.json chain_stage.boots records each boot.
    if [ "$SKIP_CHAIN" = 0 ]; then
        stage_log "  multi-boot chain stage (demon-court + deathwrite):"
        python3 - "$OUT/playback/playback-diff-result.json" <<'CHAINEOF' 2>/dev/null | while IFS= read -r line; do stage_log "    $line"; done
import json, os, sys
try:
    r = json.load(open(sys.argv[1]))
except Exception:
    print("chain results unreadable (see playback-console.log)")
    raise SystemExit
cs = r.get("chain_stage")
if cs is None:
    print("INACTIVE or harness error — see failures in playback-diff-result.json")
else:
    stages = cs.get("multi") if isinstance(cs, dict) and "multi" in cs else [cs]
    for stage in stages or []:
        stem = os.path.splitext(os.path.basename(stage.get("spec", "?")))[0]
        print(f"chain {stem}:")
        for b in stage.get("boots", []):
            print(f"  {b['boot']}: transitions={b.get('transitions','?')} dump={b.get('dump','?')} save={b.get('save','n/a')} counters={b.get('counters',{})}")
        print(f"  elapsed {stage.get('elapsed_seconds','?')}s")
CHAINEOF
    else
        stage_log "  multi-boot chain stage SKIPPED (--skip-chain)"
    fi
else
    stage_log "stage 2/3: playback comparison SKIPPED (--skip-playback)"
fi

# ---------- collect smoke ----------
if [ "$SKIP_SMOKE" = 0 ]; then
    stage_log "waiting for gmrunner smoke tour ..."
    T0=$(date +%s)
    set +e
    wait "$SMOKE_PID"
    SMOKE_RC=$?
    set -e
    stage_log "  smoke done in $(($(date +%s) - T0))s, rc=$SMOKE_RC"
    # parse the summary block
    if grep -q "^==== smoke test:" "$OUT/smoke.log"; then
        SMOKE_RESULT="$(grep -A3 '^==== smoke test:' "$OUT/smoke.log" | grep '^Result:' || true)"
        stage_log "  $SMOKE_RESULT"
        echo "$SMOKE_RESULT"
        if [ "$SMOKE_RC" != 0 ] || echo "$SMOKE_RESULT" | grep -qvE '^Result:[[:space:]]+0 distinct errors, 0 rooms with errors, 0 runner crashes, 0 unimplemented'; then
            VERDICT=FAIL
            SUMMARY="${SUMMARY}SMOKE DIVERGENCE — $SMOKE_RESULT (see $OUT/smoke.log)
"
        fi
    else
        VERDICT=FAIL
        SUMMARY="${SUMMARY}SMOKE INCOMPLETE — no summary block in $OUT/smoke.log (crash or runner failure, rc=$SMOKE_RC)
"
    fi
fi

# ---------- stage 4 (optional): official-runner oracle, informational only ----------
if [ "$ORACLE" = 1 ]; then
    stage_log "stage 4: oracle boot on official 2023.6 runner (informational, non-blocking)"
    ORACLE_APP="$REPO/spikes/moderngm-test/dr2test.app/Contents/MacOS/Mac_Runner"
    if [ -x "$ORACLE_APP" ]; then
        ORACLE_GAME="$OUT/oracle-game"
        mkdir -p "$ORACLE_GAME"
        cp "$OUT/rebuilt/data.win" "$ORACLE_GAME/"
        for f in audiogroup1.dat audiogroup2.dat voidstranger_data.csv; do
            [ -f "$OUT/rebuilt/$f" ] && cp "$OUT/rebuilt/$f" "$ORACLE_GAME/" || true
        done
        # options.ini ships with the donor, not the rebuild output
        [ -f "$(dirname "$DONOR")/options.ini" ] && cp "$(dirname "$DONOR")/options.ini" "$ORACLE_GAME/" || true
        set +e
        (cd "$ORACLE_GAME" && "$ORACLE_APP" -game "$ORACLE_GAME/data.win" \
            > "$OUT/oracle.log" 2>&1) &
        ORACLE_PID=$!
        sleep 20
        if kill -0 "$ORACLE_PID" 2>/dev/null; then
            stage_log "  oracle process alive 20s after boot (did not crash) — informational PASS"
            echo "oracle: booted rebuilt data.win without crashing (20s); log $OUT/oracle.log" \
                > "$OUT/oracle-result.txt"
        else
            wait "$ORACLE_PID"
            ORC_RC=$?
            stage_log "  oracle exited within 20s (rc=$ORC_RC) — inspect $OUT/oracle.log"
            echo "oracle: exited early rc=$ORC_RC — inspect $OUT/oracle.log" > "$OUT/oracle-result.txt"
        fi
        # NOTE: ORACLE_PID is the subshell; the actual Mac_Runner is its child.
        # Kill the runner itself or it leaks as an orphaned game window.
        ORC_CHILDREN="$(pgrep -f "Mac_Runner -game $ORACLE_GAME/data.win" 2>/dev/null || true)"
        kill "$ORACLE_PID" 2>/dev/null || true
        for op in $ORC_CHILDREN; do kill "$op" 2>/dev/null || true; done
        sleep 1
        ORC_STILL="$(pgrep -f "Mac_Runner -game $ORACLE_GAME/data.win" 2>/dev/null || true)"
        for op in $ORC_STILL; do kill -9 "$op" 2>/dev/null || true; done
        wait "$ORACLE_PID" 2>/dev/null || true
        set -e
    else
        stage_log "  oracle runner missing ($ORACLE_APP) — skipped"
        echo "oracle: runner not available" > "$OUT/oracle-result.txt"
    fi
fi

# ---------- verdict ----------
ELAPSED=$(($(date +%s) - START))
{
    echo "verdict: $VERDICT"
    echo "elapsed: ${ELAPSED}s"
    echo "artifacts: $OUT"
    [ -n "$SUMMARY" ] && printf 'divergences:\n%s' "$SUMMARY"
} > "$OUT/verdict.txt"

echo ""
echo "=== VERDICT: $VERDICT (${ELAPSED}s) ==="
if [ -n "$SUMMARY" ]; then
    printf '%s' "$SUMMARY"
fi
echo "artifacts: $OUT"

if [ "$VERDICT" = PASS ]; then
    exit 0
else
    exit 1
fi
