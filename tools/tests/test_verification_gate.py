#!/usr/bin/env python3
"""Static/contract tests for the differential verification gate (task 7).

Fast tests — no playback, no rebuild. They pin the contracts the gate depends
on so silent drift (regenerated-but-uncommitted suite, malformed inputs,
mask-window overreach, broken scripts) fails loudly in the test suite instead
of corrupting the regression gate.

Run: python3 tools/tests/test_verification_gate.py
Exit 0 = all pass, 1 = failure.
"""

import importlib
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SUITE = os.path.join(REPO, "tools/verify/playback_suite.json")
GENERATOR = os.path.join(REPO, "tools/verify/generate_playback_suite.py")
DIFFSH = os.path.join(REPO, "tools/verify/differential.sh")
PLAYBACK_DIFF = os.path.join(REPO, "tools/verify/playback_diff.py")

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_verification_gate:")

# --- suite well-formedness ---
suite = json.load(open(SUITE))
frames = sorted(int(k) for k in suite if k != "_meta")
check(len(frames) > 100, f"suite has many frame entries ({len(frames)})")
check(all(isinstance(suite[k]["keysPressed"], list) and isinstance(suite[k]["keysReleased"], list)
          for k in suite if k != "_meta"),
      "every frame entry has keysPressed/keysReleased arrays")
check(all(isinstance(v, int) and 0 <= v < 256
          for k in suite if k != "_meta"
          for v in suite[k]["keysPressed"] + suite[k]["keysReleased"]),
      "all key codes are GML vk-range ints 0-255")

# every pressed key is eventually released (no stuck keys at suite end)
held = set()
for f in frames:
    e = suite[str(f)]
    for v in e["keysReleased"]:
        held.discard(v)
    for v in e["keysPressed"]:
        held.add(v)
check(not held, f"no keys left held at end of suite (held: {sorted(held)})")

# _meta contract
meta = suite.get("_meta", {})
exit_frame = int(meta.get("exit_frame", 0))
check(exit_frame > max(frames) + 100,
      f"exit_frame {exit_frame} is well past the last input frame {max(frames)}")
check("seed" in meta, "_meta carries the pinned seed")

# the suite actually contains the three required additions' inputs:
# ENTER (13) pause taps, RIGHT (39) push taps inside the rm_0008 window,
# menu navigation in rm_0019
enters = [f for f in frames if 13 in suite[str(f)]["keysPressed"]]
check(len(enters) >= 2, f"pause open/close ENTER taps present (frames {enters})")
rm0008_rights = [f for f in frames if 2800 <= f < 3000 and 39 in suite[str(f)]["keysPressed"]]
check(len(rm0008_rights) >= 3, f"rm_0008 push sequence RIGHT taps present ({rm0008_rights})")

# --- generator drift guard: the committed file is exactly what the generator
# produces. Capture bytes, regenerate, compare — any hand-edit of the JSON that
# bypasses the generator (or a generator edit without regeneration) trips this.
before = open(SUITE, "rb").read()
proc = subprocess.run([sys.executable, GENERATOR], capture_output=True, text=True)
check(proc.returncode == 0, f"generator runs clean ({proc.stderr.strip()[:100]})")
after = open(SUITE, "rb").read()
check(before == after, "committed playback_suite.json is byte-identical to generator output (no drift)")
check(b'"_meta"' in after, "committed suite carries _meta")

# --- volatile mask sanity ---
sys.path.insert(0, os.path.join(REPO, "tools/verify"))
import playback_diff  # noqa: E402

importlib.reload(playback_diff)  # never trust a stale cached module: the masks evolve
masks = playback_diff.VOLATILE_MASKS
check("Player Info" in masks, "volatile mask pins Player Info")
total_payload_hex = 1810  # ds_player_info grid hex length (fixed grid size)
masked = sum(hi - lo for lo, hi, _a in masks["Player Info"])
check(masked < total_payload_hex * 0.05,
      f"mask covers only {masked}/{total_payload_hex} hex chars ({100*masked/total_payload_hex:.1f}%) — overreach would gut save comparison")

# mask application: a synthetic Player Info line is masked exactly in-window —
# absolute windows at their positions AND end-relative windows near the tail.
# Regression evidence: out/verify/20261128-014748 backups carry a 16-hex-shorter
# payload than save.vs (1794 vs 1810), shifting the timestamp doubles — only
# end-relative masking catches them in both lengths.
for plen in (1810, 1794):
    line = 'Player Info="' + "A" * plen + '"\n'
    out = playback_diff.mask_volatile(line)
    payload = out.split('"')[1]
    lo, hi, anchor = masks["Player Info"][0]
    assert anchor == "start"
    check(payload[lo:hi] == "0" * (hi - lo), f"mask zeroes first absolute window (len {plen})")
    # end-relative windows: last two entries
    for lo, hi, anchor in masks["Player Info"]:
        if anchor != "end":
            continue
        lo_a, hi_a = plen + lo, plen + hi
        check(payload[lo_a:hi_a] == "0" * (hi_a - lo_a),
              f"mask zeroes end-relative window [{lo},{hi}) at len {plen}")
    check(payload[100] == "A" and payload[plen - 1] == "A" and payload[plen - 1500] == "A",
          f"mask leaves out-of-window bytes untouched at len {plen} (sensitivity witness)")

# --------------------------------------------------------------------------
# harness-primitive unit tests
# --------------------------------------------------------------------------

# --- parse_log boot-phase error visibility (I4 regression) ---
# Before the fix, every line — including Error:/Fatal — was skipped until the
# first room-load line, so boot-chain errors never reached the comparison.
import tempfile

def parse_synthetic(text):
    with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
        f.write(text)
        p = f.name
    try:
        return playback_diff.base.parse_log(p)
    finally:
        os.unlink(p)

boot_log = (
    "Frame 0 (Start)\n"
    "boot noise line\n"
    "Error: boot-chain failure before any room\n"
    "Warning: boot warning one\n"
    "Runner: Room loaded: rm_00 (room 12)\n"
    "Frame 10 (Start)\n"
    "Error: post-room error\n"
    "Frame 20 (Start)\n"
    "Room changed: rm_00 (room 12) -> rm_0001 (room 30)\n"
)
parsed = parse_synthetic(boot_log)
check(parsed["errors"] == ["Error: boot-chain failure before any room", "Error: post-room error"],
      f"parse_log captures boot-phase AND post-room errors (got {parsed['errors']})")
check(parsed["warnings_count"] == 1, "parse_log counts pre-room warnings")
check(parsed["initial_room"] == "rm_00", "parse_log initial-room attribution intact")
seg_ok = (len(parsed["segments"]) == 2 and parsed["segments"][0]["room"] == "rm_00"
          and parsed["segments"][0]["exit_frame"] == 20 and parsed["segments"][1]["room"] == "rm_0001"
          and parsed["segments"][1]["entry_frame"] == 20)
check(seg_ok, f"parse_log room-segment attribution unchanged (got {parsed['segments']})")
fatal_log = "Fatal: crash during boot\n"
parsed_fatal = parse_synthetic(fatal_log)
check(parsed_fatal["errors"] == ["Fatal: crash during boot"] and parsed_fatal["initial_room"] is None,
      "parse_log captures Fatal lines even when no room ever loads")

# --- differential.sh statics ---
check(os.access(DIFFSH, os.X_OK), "differential.sh is executable")
proc = subprocess.run(["bash", "-n", DIFFSH], capture_output=True, text=True)
check(proc.returncode == 0, "differential.sh passes bash -n syntax check")
helpout = subprocess.run(["bash", DIFFSH, "--help"], capture_output=True, text=True)
check("--skip-smoke" in (helpout.stdout + helpout.stderr), "differential.sh documents --skip-smoke")
diffsh_src = open(DIFFSH).read()
check("--verify-roundtrip" in diffsh_src,
      "gate passes --verify-roundtrip to the rebuild (room representability is part of the contract)")
check("rebuild-report.json" in diffsh_src and "unsupportedDiffs" in diffsh_src and "pinned" in diffsh_src,
      "gate parses rebuild-report.json degradation surfaces (pinned/errors/unmapped/missing/unsupported/roundtrip)")

# --- playback_diff reuses the proven harness primitives ---
check(hasattr(playback_diff.base, "verify_donor_sha256"), "playback_diff reuses donor sha256 preflight")
check(hasattr(playback_diff.base, "compare_dumps"), "playback_diff reuses the normalized dump comparison")

# --- C1 dynamic proof: a compile-breaking tree edit must fail the gate
#     NAMING the pinned entry, with a pristine-tree negative control ---
# Mirrors the tamper-proof methodology: the check is meaningless unless the
# failure mode is proven reachable (positive) and the pass mode stays clean
# (negative control). Both runs skip playback/smoke — the degradation verdict
# lands in stage 1 before either behavioral stage.
SKIP_DYNAMIC = "--skip-dynamic" in sys.argv

def copy_tree_hardlinks(src, dst):
    import shutil as _sh
    n = 0
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_root = os.path.join(dst, rel) if rel != "." else dst
        os.makedirs(target_root, exist_ok=True)
        for f in files:
            s = os.path.join(root, f)
            t = os.path.join(target_root, f)
            if os.path.lexists(t):
                os.remove(t)
            try:
                os.link(s, t)
            except OSError:
                _sh.copyfile(s, t)
            n += 1
    return n

def replace_write_bytes(p, data):
    """Write-by-replacement — MANDATORY on hardlinked trees: truncate-in-place
    corrupts every hardlink sibling (real tree, decompiled/, original/)."""
    if os.path.lexists(p):
        os.remove(p)
    with open(p, "wb") as fh:
        fh.write(data)

def run_gate(tree_dir, out_root):
    """Returns (rc, stdout+stderr)."""
    proc = subprocess.run(
        ["bash", DIFFSH, "--tree", tree_dir, "--out", out_root, "--skip-smoke", "--skip-playback"],
        capture_output=True, text=True, timeout=900)
    return proc.returncode, proc.stdout + proc.stderr

if SKIP_DYNAMIC:
    print("  SKIP dynamic gate proof (--skip-dynamic)")
else:
    import shutil
    dyn = tempfile.mkdtemp(prefix="gate-dynamic-")
    try:
        # ---- negative control: pristine tree must PASS stage 1+2 skipped ----
        ctrl_out = os.path.join(dyn, "ctrl-out")
        print("  control run: pristine tree gate (--skip-smoke --skip-playback) ...", flush=True)
        rc, output = run_gate(os.path.join(REPO, "tree"), ctrl_out)
        check(rc == 0,
              f"negative control: pristine tree passes the gate with skipped behavioral stages (rc={rc})" +
              ("" if rc == 0 else " — output tail: " + output[-400:]))
        check("rebuild report clean" in output,
              "control run reports a clean rebuild report")

        # ---- positive: compile-breaking GML edit must FAIL the gate naming the pin ----
        probe_tree = os.path.join(dyn, "probe-tree")
        os.makedirs(probe_tree)
        copy_tree_hardlinks(os.path.join(REPO, "tree"), probe_tree)
        gml_dir = os.path.join(probe_tree, "gml")
        victim = None
        for cand in sorted(os.listdir(gml_dir)):
            if cand.startswith("gml_GlobalScript_") and os.path.getsize(os.path.join(gml_dir, cand)) < 4000:
                victim = cand
                break
        check(victim is not None, "found a small gml_GlobalScript victim for the compile-break probe")
        if victim:
            victim_path = os.path.join(gml_dir, victim)
            original = open(victim_path, "rb").read()
            replace_write_bytes(victim_path, original + b"\nif (\n")  # unterminated: guaranteed parse error
            probe_out = os.path.join(dyn, "probe-out")
            print(f"  probe run: compile-broken {victim} through the gate ...", flush=True)
            rc, output = run_gate(probe_tree, probe_out)
            check(rc != 0, f"compile-breaking tree edit fails the gate (rc={rc}, want nonzero)")
            victim_entry = victim[:-len(".gml")]
            check(("pinned: " + victim_entry) in output,
                  f"gate failure output NAMES the pinned entry {victim_entry}")
            check("playback comparison done" not in output,
                  "gate fails in the rebuild stage, before any behavioral stage runs (dropped-edit class)")
            # the degradation must be reported as degradation, not as behavioral divergence
            check("REBUILD DEGRADED" in output or "edits did not land" in output,
                  "gate frames the failure as dropped tree edits, not behavioral divergence")
    finally:
        shutil.rmtree(dyn, ignore_errors=True)

print()
if failures:
    print(f"FAILED: {len(failures)} checks")
    sys.exit(1)
print("all checks passed")
sys.exit(0)
