#!/usr/bin/env python3
"""Static/contract tests for the IDE-artifact behavioral diff (task 8).

Fast tests — no playback, no IDE compile. They pin the contracts
tools/verify/ide_diff.sh and tools/verify/ide_extract.py depend on:

  * extraction correctness: game.ios -> data.win verbatim, audiogroup .dat
    files by their COMPILED names (the 2024.14 AGRP chunk of the IDE artifact
    carries path strings — audiogroup_music.dat / audiogroup_soundeffects.dat —
    which butterscotch's miniaudio backend resolves by path; renaming to the
    original's audiogroup%d.dat fallback scheme would be wrong), csv/options
    carried along, chain-of-custody sha256 in the extract report.
  * source resolution: newest out/igor*/compile-*/assets/game.ios wins over
    the installed app; Resources-layout and compile-layout both resolve.
  * negative paths: garbage magic, missing game.ios, missing audiogroups
    (non-fatal, must be reported as warnings not silently dropped).
  * playback-diff result schema validation: the verdict shape the merged gate
    consumes (verdict/evidence/failures/orig/rebuilt + per-side keys).

Run: python3 tools/tests/test_ide_diff.py
Exit 0 = all pass, 1 = failure.
"""

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IDE_DIFF_SH = os.path.join(REPO, "tools/verify/ide_diff.sh")
IDE_EXTRACT = os.path.join(REPO, "tools/verify/ide_extract.py")

failures = []


def check(cond, label):
    print(("  PASS " if cond else "  FAIL ") + label)
    if not cond:
        failures.append(label)


print("test_ide_diff:")

# --- statics ---
check(os.path.exists(IDE_EXTRACT), "ide_extract.py exists")
check(os.path.exists(IDE_DIFF_SH), "ide_diff.sh exists")
if os.path.exists(IDE_DIFF_SH):
    check(os.access(IDE_DIFF_SH, os.X_OK), "ide_diff.sh is executable")
    proc = subprocess.run(["bash", "-n", IDE_DIFF_SH], capture_output=True, text=True)
    check(proc.returncode == 0, "ide_diff.sh passes bash -n syntax check")
    helpout = subprocess.run(["bash", IDE_DIFF_SH, "--help"], capture_output=True, text=True)
    help_text = helpout.stdout + helpout.stderr
    check("--source" in help_text, "ide_diff.sh documents --source")
    check("--out" in help_text, "ide_diff.sh documents --out")

if not os.path.exists(IDE_EXTRACT):
    print("\nFAILED: ide_extract.py missing — cannot run contract tests")
    sys.exit(1)

sys.path.insert(0, os.path.join(REPO, "tools/verify"))
import ide_extract  # noqa: E402


# --- fixture helpers ---
def make_game_ios(path, payload_len=256, magic=b"FORM"):
    """Minimal IFF-shaped blob: FORM + size + GEN8 + padding."""
    body = magic + struct.pack("<I", payload_len) + b"GEN8" + bytes(payload_len)
    with open(path, "wb") as f:
        f.write(body)
    return body


def make_compile_layout(root):
    """<root>/assets/game.ios + <root>/audiogroup_*.dat + csv + options.ini."""
    os.makedirs(os.path.join(root, "assets"))
    blob = make_game_ios(os.path.join(root, "assets", "game.ios"))
    files = {}
    for name, content in [
        ("audiogroup_music.dat", b"MUSICDATA" * 100),
        ("audiogroup_soundeffects.dat", b"SFXDATA" * 100),
        ("voidstranger_data.csv", b"id,name\n1,test\n"),
        ("options.ini", b"[main]\nx=1\n"),
    ]:
        p = os.path.join(root, name)
        with open(p, "wb") as f:
            f.write(content)
        files[name] = content
    return blob, files


def make_resources_layout(root):
    """<root>/game.ios + dats in the SAME dir (installed .app Resources shape)."""
    blob = make_game_ios(os.path.join(root, "game.ios"))
    files = {}
    for name, content in [
        ("audiogroup_music.dat", b"MUSICDATA" * 100),
        ("audiogroup_soundeffects.dat", b"SFXDATA" * 100),
        ("voidstranger_data.csv", b"id,name\n1,test\n"),
        ("options.ini", b"[main]\nx=1\n"),
    ]:
        p = os.path.join(root, name)
        with open(p, "wb") as f:
            f.write(content)
        files[name] = content
    return blob, files


tmp = tempfile.mkdtemp(prefix="ide-diff-test-")
try:
    # --- extraction correctness: compile layout ---
    src = os.path.join(tmp, "compile-void")
    os.makedirs(src)
    blob, files = make_compile_layout(src)
    dest = os.path.join(tmp, "extracted-compile")
    report = ide_extract.extract(src, dest)
    check(report is not None and os.path.isdir(dest), "extract() creates dest dir (compile layout)")
    dw = os.path.join(dest, "data.win")
    check(os.path.exists(dw), "extracted data.win exists")
    if os.path.exists(dw):
        check(open(dw, "rb").read() == blob, "data.win is byte-identical to game.ios")
    for name, content in files.items():
        p = os.path.join(dest, name)
        check(os.path.exists(p) and open(p, "rb").read() == content,
              f"extracted {name} byte-identical (compiled name preserved, NOT renamed)")
    rep_path = os.path.join(dest, "extract-report.json")
    check(os.path.exists(rep_path), "extract-report.json written")
    if os.path.exists(rep_path):
        rep = json.load(open(rep_path))
        check("files" in rep and "source_dir" in rep and "game_ios" in rep,
              "extract report carries source_dir/game_ios/files keys")
        import hashlib
        want = hashlib.sha256(blob).hexdigest()
        entries = {f["dest"]: f for f in rep.get("files", [])}
        dw_entry = entries.get("data.win")
        check(dw_entry is not None and dw_entry.get("sha256") == want,
              "extract report sha256 chain-of-custody for data.win matches game.ios bytes")
        check(all(entries.get(n) is not None for n in files),
              "extract report covers every runtime asset")
        check(rep.get("warnings", []) == [], "complete compile-layout extraction has no warnings")

    # --- extraction correctness: Resources layout (.app shape) ---
    src_r = os.path.join(tmp, "Resources")
    os.makedirs(src_r)
    blob_r, files_r = make_resources_layout(src_r)
    dest_r = os.path.join(tmp, "extracted-resources")
    ide_extract.extract(src_r, dest_r)
    check(open(os.path.join(dest_r, "data.win"), "rb").read() == blob_r,
          "Resources-layout extraction: data.win byte-identical")
    check(os.path.exists(os.path.join(dest_r, "audiogroup_music.dat")),
          "Resources-layout extraction: audiogroups found next to game.ios")

    # --- negative: garbage magic refused ---
    src_bad = os.path.join(tmp, "compile-bad")
    os.makedirs(os.path.join(src_bad, "assets"))
    make_game_ios(os.path.join(src_bad, "assets", "game.ios"), magic=b"NOPE")
    dest_bad = os.path.join(tmp, "extracted-bad")
    bad_refused = False
    try:
        ide_extract.extract(src_bad, dest_bad)
    except Exception:
        bad_refused = True
    check(bad_refused and not os.path.exists(os.path.join(dest_bad, "data.win")),
          "non-FORM game.ios refused (no silent extraction of a wrong artifact)")

    # --- negative: missing game.ios ---
    src_empty = os.path.join(tmp, "compile-empty")
    os.makedirs(src_empty)
    missing_refused = False
    try:
        ide_extract.extract(src_empty, os.path.join(tmp, "extracted-empty"))
    except Exception:
        missing_refused = True
    check(missing_refused, "source without game.ios raises")

    # --- missing audiogroups: non-fatal but reported ---
    src_noag = os.path.join(tmp, "compile-noag")
    os.makedirs(os.path.join(src_noag, "assets"))
    make_game_ios(os.path.join(src_noag, "assets", "game.ios"))
    with open(os.path.join(src_noag, "voidstranger_data.csv"), "wb") as f:
        f.write(b"id\n")
    dest_noag = os.path.join(tmp, "extracted-noag")
    rep_noag = ide_extract.extract(src_noag, dest_noag)
    check(os.path.exists(os.path.join(dest_noag, "data.win")),
          "extraction without audiogroups still produces data.win (audio absence is non-fatal)")
    check(len(rep_noag.get("warnings", [])) >= 1,
          "missing audiogroups surface as report warnings, not silence")

    # --- CLI path: extract subcommand round-trip + exit codes ---
    cli_dest = os.path.join(tmp, "extracted-cli")
    proc = subprocess.run([sys.executable, IDE_EXTRACT, "extract",
                           "--source", src, "--dest", cli_dest],
                          capture_output=True, text=True)
    check(proc.returncode == 0 and os.path.exists(os.path.join(cli_dest, "data.win")),
          f"CLI extract rc=0 and produces data.win (stderr: {proc.stderr.strip()[:120]})")
    proc = subprocess.run([sys.executable, IDE_EXTRACT, "extract",
                           "--source", src_empty, "--dest", os.path.join(tmp, "extracted-cli-bad")],
                          capture_output=True, text=True)
    check(proc.returncode != 0, "CLI extract nonzero on missing game.ios")

    # --- default source resolution: newest compile wins over older and app ---
    fakeroot = os.path.join(tmp, "fakerepo")
    older = os.path.join(fakeroot, "out", "igor-t6", "compile-x")
    newer = os.path.join(fakeroot, "out", "igor-t7enum", "compile-void")
    for d in (older, newer):
        os.makedirs(os.path.join(d, "assets"))
    make_game_ios(os.path.join(older, "assets", "game.ios"), payload_len=64)
    make_game_ios(os.path.join(newer, "assets", "game.ios"), payload_len=128)
    # force deterministic mtimes: older strictly older
    os.utime(os.path.join(older, "assets", "game.ios"), (1000000000, 1000000000))
    os.utime(os.path.join(newer, "assets", "game.ios"), (1700000000, 1700000000))
    resolved = ide_extract.resolve_default_source(fakeroot)
    check(resolved is not None and os.path.normpath(resolved) == os.path.normpath(newer),
          f"default source resolution picks newest compile dir (got {resolved})")

    # resolution falls back to the installed app Resources when no compile exists
    approot = os.path.join(tmp, "fakeapprepo")
    os.makedirs(approot)
    res = ide_extract.resolve_default_source(approot)
    app_resources = "/Users/fabzter/gamemakerstudio2/GM_MAC/void_stranger/Void Stranger.app/Contents/Resources"
    if os.path.exists(os.path.join(app_resources, "game.ios")):
        check(res is not None and os.path.normpath(res) == os.path.normpath(app_resources),
              f"resolution falls back to installed app Resources (got {res})")
    else:
        check(res is None, "resolution returns None when nothing exists anywhere")

    # --- playback-diff result schema validation ---
    good = {
        "verdict": "PASS",
        "exit_frame": 5800,
        "seed": 1337,
        "suite": "/x/suite.json",
        "evidence": ["a"],
        "failures": [],
        "orig": {"transitions": 21, "segments": [], "errors": [], "completed": True,
                 "save_facts": {"save_present": True}},
        "rebuilt": {"transitions": 21, "segments": [], "errors": [], "completed": True,
                    "save_facts": {"save_present": True}},
    }
    good_path = os.path.join(tmp, "good-result.json")
    with open(good_path, "w") as f:
        json.dump(good, f)
    ok, problems = ide_extract.validate_result(good_path)
    check(ok is True and problems == [], f"schema validation accepts a well-formed result ({problems})")

    for label, mutate in [
        ("missing verdict", lambda d: d.pop("verdict")),
        ("bad verdict value", lambda d: d.update(verdict="MAYBE")),
        ("missing orig side", lambda d: d.pop("orig")),
        ("orig missing transitions", lambda d: d["orig"].pop("transitions")),
        ("rebuilt missing save_facts", lambda d: d["rebuilt"].pop("save_facts")),
        ("failures not a list", lambda d: d.update(failures="x")),
    ]:
        import copy
        broken = copy.deepcopy(good)
        mutate(broken)
        bp = os.path.join(tmp, "broken-result.json")
        with open(bp, "w") as f:
            json.dump(broken, f)
        ok, problems = ide_extract.validate_result(bp)
        check(ok is False and len(problems) >= 1, f"schema validation rejects: {label}")

    # CLI validate subcommand
    proc = subprocess.run([sys.executable, IDE_EXTRACT, "validate", "--result", good_path],
                          capture_output=True, text=True)
    check(proc.returncode == 0, "CLI validate rc=0 on well-formed result")

finally:
    shutil.rmtree(tmp, ignore_errors=True)

print()
if failures:
    print(f"FAILED: {len(failures)} checks")
    sys.exit(1)
print("all checks passed")
sys.exit(0)
