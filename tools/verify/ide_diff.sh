#!/usr/bin/env bash
# ide_diff.sh — Tier-A behavioral verification of the IDE-compiled artifact.
#
# ONE command proving that the GameMaker IDE (igor) compile of the regenerated
# yyp is behaviorally identical to the original donor game:
#
#   tools/verify/ide_diff.sh
#
# Stages:
#   1. extract   ide_extract.py: game.ios -> data.win verbatim + compiled
#                audiogroup .dat files (by their compiled names — the 2024.14
#                AGRP chunk carries path strings butterscotch resolves) + csv +
#                options.ini, sha256 chain-of-custody in extract-report.json
#   2. diff      playback_diff.py original-vs-ide: room sequence, zero runtime
#                errors, frame budget, per-room frame counts (+-1 jitter),
#                end-state frame dumps normalized, save-write-verify cycle
#   3. validate  the playback-diff result json against the gate schema
#
# Exit 0 = PASS (behaviorally identical), 1 = behavioral divergence, 2 = harness
# error. All artifacts land in out/ide-diff/<timestamp>/ — nothing is deleted.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUTROOT="$REPO/out/ide-diff"
SUITE="$REPO/tools/verify/playback_suite.json"
SOURCE=""
STAMP="$(date +%Y%m%d-%H%M%S)"

usage() {
    cat <<EOF
usage: tools/verify/ide_diff.sh [options]

options:
  --source DIR   IDE compile output dir (containing assets/game.ios) or
                 installed app Resources dir. Default: newest
                 out/igor*/compile-*/assets/game.ios, else the installed
                 Void Stranger.app Resources.
  --out DIR      artifact root (default: out/ide-diff)
  --suite FILE   playback suite (default: tools/verify/playback_suite.json)
  -h, --help     this help

exit: 0 PASS (IDE artifact behaviorally identical to donor), 1 behavioral
  divergence (REAL generation bugs — investigate at the source), 2 harness error
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --source) SOURCE="$2"; shift 2 ;;
        --out) OUTROOT="$2"; shift 2 ;;
        --suite) SUITE="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "error: unknown option $1" >&2; usage >&2; exit 2 ;;
    esac
done

OUT="$OUTROOT/$STAMP"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"   # absolute — playback dumps depend on it
LATEST="$OUTROOT/latest"
ln -sfn "$OUT" "$LATEST"

stage_log() { echo "[$(date +%H:%M:%S)] $*" | tee -a "$OUT/gate.log"; }
fail_hard() {
    stage_log "HARNESS ERROR: $*"
    echo "HARNESS ERROR: $*" >&2
    exit 2
}

stage_log "ide artifact diff — artifacts: $OUT"

# ---------- preflight ----------
[ -f "$SUITE" ] || fail_hard "playback suite missing: $SUITE"
[ -x "$REPO/spikes/butterscotch-vs/build/butterscotch" ] \
    || fail_hard "butterscotch binary missing: $REPO/spikes/butterscotch-vs/build/butterscotch"
[ -f "$REPO/original/data.win" ] || fail_hard "donor original missing: $REPO/original/data.win"

START=$(date +%s)

# ---------- stage 1: extraction ----------
stage_log "stage 1/3: extract game.ios -> runner-consumable game dir"
EXTRACT_DIR="$OUT/rebuilt-ide"
EXTRACT_ARGS=(extract --dest "$EXTRACT_DIR")
[ -n "$SOURCE" ] && EXTRACT_ARGS+=(--source "$SOURCE")
set +e
python3 "$REPO/tools/verify/ide_extract.py" "${EXTRACT_ARGS[@]}" \
    > "$OUT/extract.log" 2>&1
EXTRACT_RC=$?
set -e
cat "$OUT/extract.log"
[ "$EXTRACT_RC" = 0 ] || fail_hard "extraction failed (see $OUT/extract.log)"
[ -f "$EXTRACT_DIR/data.win" ] || fail_hard "extraction produced no data.win"
stage_log "  extraction rc=0 — chain-of-custody: $EXTRACT_DIR/extract-report.json"

# ---------- stage 1b: big-file digest verification (bash-side) ----------
# Python extraction intentionally records only a 1MiB head+tail sample hash
# for big files (any python process deep-reading ~670MB+ dies to SIGKILL in a
# bash context — CORRECTED root cause: the OMP bash harness watchdog killing
# long-lived processes in probabilistic ~0.4s-CPU windows, NOT host jetsam or
# memory pressure as originally theorized; the jetsam/dyld/env-var theories
# were systematically disproven 2026-11-28, see task-8-report.md and
# skill:omp-bash-137-long-lived-processes — the tiny shasum binary survives).
# The full chain-of-custody therefore completes here, in bash: every big
# file's SOURCE and EXTRACTED digests must match exactly (they are clonefile
# copies, byte-identical by construction — this confirms it and pins the
# provenance).
DIGEST_PROOF="$OUT/bigfile-digests.txt"
: > "$DIGEST_PROOF"
DIGEST_FAIL=0
BIGLIST="$OUT/bigfile-list.txt"
python3 - "$EXTRACT_DIR/extract-report.json" > "$BIGLIST" <<'DIGESTEOF'
import json, sys
for f in json.load(open(sys.argv[1]))["files"]:
    if f["bytes"] > 64 * 1024 * 1024:
        print(f["dest"] + "\t" + f["source"])
DIGESTEOF
while IFS=$'\t' read -r bdest bsource; do
    [ -n "$bdest" ] || continue
    srcsum="$(shasum -a 256 "$bsource" | awk '{print $1}')"
    dstsum="$(shasum -a 256 "$EXTRACT_DIR/$bdest" | awk '{print $1}')"
    {
        printf '%s\n' "$bdest"
        printf '  source    %s sha256=%s\n' "$bsource" "$srcsum"
        printf '  extracted %s sha256=%s\n' "$EXTRACT_DIR/$bdest" "$dstsum"
    } | tee -a "$DIGEST_PROOF"
    if [ "$srcsum" != "$dstsum" ]; then
        echo "  DIGEST MISMATCH — extraction corrupted $bdest" | tee -a "$DIGEST_PROOF"
        DIGEST_FAIL=1
    else
        echo "  digests identical (clonefile chain-of-custody verified)" >> "$DIGEST_PROOF"
    fi
done < "$BIGLIST"
if [ -s "$DIGEST_PROOF" ]; then
    stage_log "  big-file digests verified bash-side: $DIGEST_PROOF"
fi
if [ "$DIGEST_FAIL" != 0 ]; then
    fail_hard "big-file digest mismatch — extraction corrupted (see $DIGEST_PROOF)"
fi

# ---------- stage 1c: asset-level audio verification of the IDE artifact ----------
# Byte-level proof that every tree sound asset flows through the Igor compile
# correctly: SOND membership/order/scalars/flags vs the donor baseline,
# audiogroup membership + positional ordering, payload byte equality against
# tree sources. Runs on the CHAIN-VERIFIED extracted copies (game.ios +
# audiogroup_<name>.dat are clonefile-verbatim from the compile output,
# digest-proven in stage 1b above). The compiled artifact carries the
# documented compressed-ogg file-field waiver (donor-era wav provenance
# irreproducible by construction) — PASS_WITH_WAIVERS exits 0 and is
# reported in the evidence, FAIL exits 1.
stage_log "stage 1c/3: asset-level audio verification (IDE compile path)"
AUDIO_PLAN="$OUT/audio-ide"
set +e
python3 "$REPO/tools/verify/compare_audio.py" plan     --mode compiled --blob "$EXTRACT_DIR/data.win" --dat-dir "$EXTRACT_DIR"     --tree "$REPO/tree" --plan-dir "$AUDIO_PLAN"     > "$OUT/audio-plan.log" 2>&1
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
python3 "$REPO/tools/verify/compare_audio.py" collect     --plan-dir "$AUDIO_PLAN" --json "$OUT/audio-ide-result.json"     > "$OUT/audio-collect.log" 2>&1
ACOLLECT_RC=$?
set -e
cat "$OUT/audio-collect.log"
if [ "$ACOLLECT_RC" = 2 ]; then
    fail_hard "audio verification collect stage harness error (see $OUT/audio-collect.log)"
fi
if [ "$ACOLLECT_RC" != 0 ]; then
    echo ""
    echo "=== VERDICT: FAIL — IDE artifact audio divergence (asset-level) ==="
    echo "  audio report: $OUT/audio-ide-result.json"
    exit 1
fi
AUDIO_VERDICT="$(python3 -c "import json; print(json.load(open('$OUT/audio-ide-result.json'))['verdict'])")"
if [ "$AUDIO_VERDICT" = "PASS_WITH_WAIVERS" ]; then
    stage_log "  audio verification PASS_WITH_WAIVERS — documented compressed-ogg file-field waivers only"
else
    stage_log "  audio verification PASS — all 325 assets byte-traced"
fi

# ---------- stage 2: playback diff ----------
stage_log "stage 2/3: butterscotch playback comparison original-vs-ide-artifact"
set +e
python3 "$REPO/tools/verify/playback_diff.py" \
    --original "$REPO/original" \
    --rebuilt "$EXTRACT_DIR" \
    --suite "$SUITE" \
    --out "$OUT/playback" \
    --chain "$REPO/tools/verify/demoncourt_chain.json,$REPO/tools/verify/deathsave_chain.json" \
    > "$OUT/playback-console.log" 2>&1
PB_RC=$?
set -e
cat "$OUT/playback-console.log"
stage_log "  playback comparison done, rc=$PB_RC"
if [ "$PB_RC" = 2 ]; then
    fail_hard "playback harness error (see $OUT/playback-console.log)"
fi

# ---------- stage 3: result schema validation ----------
# The verdict json IS the contract consumed downstream — validate its shape
# before trusting either a PASS or a FAIL.
RESULT="$OUT/playback/playback-diff-result.json"
[ -f "$RESULT" ] || fail_hard "playback diff produced no result json: $RESULT"
set +e
python3 "$REPO/tools/verify/ide_extract.py" validate --result "$RESULT" \
    > "$OUT/validate.log" 2>&1
VAL_RC=$?
set -e
cat "$OUT/validate.log"
if [ "$VAL_RC" != 0 ]; then
    fail_hard "playback-diff result violates the gate schema — harness contract broken"
fi

VERDICT="$(python3 -c "import json; print(json.load(open('$RESULT'))['verdict'])")"
DURATION=$(($(date +%s) - START))

if [ "$PB_RC" != 0 ] || [ "$VERDICT" = "FAIL" ]; then
    echo ""
    echo "=== VERDICT: FAIL (behavioral divergence — original vs IDE artifact) ==="
    echo "  These are REAL generation bugs: the IDE compile proved the yyp+igor"
    echo "  path byte-level correct (boot PASS); any divergence here lives in the"
    echo "  generation pipeline (yypgen/gml extraction), not the harness."
    echo "  result: $RESULT"
    echo "  extract chain-of-custody: $EXTRACT_DIR/extract-report.json"
    exit 1
fi

if [ "$VERDICT" = "PASS_WITH_MASKS" ]; then
    MASK_COUNT="$(python3 -c "import json; print(len(json.load(open('$RESULT')).get('harness_masks', [])))")"
    echo ""
    echo "=== VERDICT: PASS_WITH_MASKS — IDE artifact behaviorally identical to donor"
    echo "    modulo $MASK_COUNT documented cross-generation harness-artifact masks (${DURATION}s) ==="
    echo "  Every masked cell is enumerated with instance/cell/values/justification in"
    echo "  the result json harness_masks key — read it before trusting this verdict."
    echo "  result: $RESULT"
    echo "  extract chain-of-custody: $EXTRACT_DIR/extract-report.json"
    exit 0
fi

echo ""
echo "=== VERDICT: PASS — IDE artifact behaviorally identical to donor (${DURATION}s) ==="
echo "  result: $RESULT"
echo "  extract chain-of-custody: $EXTRACT_DIR/extract-report.json"
exit 0
