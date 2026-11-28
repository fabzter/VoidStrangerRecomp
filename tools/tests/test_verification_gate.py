#!/usr/bin/env python3
"""Static/contract tests for the differential verification gate (task 7).

Fast tests — no playback, no rebuild. They pin the contracts the gate depends
on so silent drift (regenerated-but-uncommitted suite, malformed inputs,
mask-window overreach, broken scripts) fails loudly in the test suite instead
of corrupting the regression gate.

Run: python3 tools/tests/test_verification_gate.py
Exit 0 = all pass, 1 = failure.
"""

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

masks = playback_diff.VOLATILE_MASKS
check("Player Info" in masks, "volatile mask pins Player Info")
total_payload_hex = 1810  # ds_player_info grid hex length (fixed grid size)
masked = sum(hi - lo for lo, hi in masks["Player Info"])
check(masked < total_payload_hex * 0.05,
      f"mask covers only {masked}/{total_payload_hex} hex chars ({100*masked/total_payload_hex:.1f}%) — overreach would gut save comparison")

# mask application: a synthetic Player Info line is masked exactly in-window
line = 'Player Info="' + "A" * 1810 + '"\n'
out = playback_diff.mask_volatile(line)
payload = out.split('"')[1]
lo, hi = masks["Player Info"][0]
check(payload[lo:hi] == "0" * (hi - lo), "mask zeroes the first volatile window")
check(payload[100] == "A" and payload[1700] == "A",
      "mask leaves out-of-window bytes untouched (sensitivity witness)")

# --- differential.sh statics ---
check(os.access(DIFFSH, os.X_OK), "differential.sh is executable")
proc = subprocess.run(["bash", "-n", DIFFSH], capture_output=True, text=True)
check(proc.returncode == 0, "differential.sh passes bash -n syntax check")
helpout = subprocess.run(["bash", DIFFSH, "--help"], capture_output=True, text=True)
check("--skip-smoke" in (helpout.stdout + helpout.stderr), "differential.sh documents --skip-smoke")

# --- playback_diff reuses the proven harness primitives ---
check(hasattr(playback_diff.base, "verify_donor_sha256"), "playback_diff reuses donor sha256 preflight")
check(hasattr(playback_diff.base, "compare_dumps"), "playback_diff reuses the normalized dump comparison")

print()
if failures:
    print(f"FAILED: {len(failures)} checks")
    sys.exit(1)
print("all checks passed")
sys.exit(0)
