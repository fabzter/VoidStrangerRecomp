#!/usr/bin/env python3
"""Apply enum canonicalization to the live tree/gml corpus — phase-3 yyp task 2.

Consumes tools/yypgen/enums.py (task 1) and rewrites tree/gml in place:

  1. TRANSFORM every .gml file through canonicalize_enums — stripping inline
     enum declarations (UTMT's per-file `enum UnknownEnum` plus the task-6
     enrichment's duplicated family decls) and resolving UnknownEnum.Value_N
     references into the family enums / synthesized unknownvalue members.
  2. WRITE exactly one canonical declarations file,
     tree/gml/gml_GlobalScript_enum_decls.gml (flat — tree/gml has no subdirs),
     carrying the six family enums plus unknownvalue with every member the
     corpus references (integer identity: unknown_N = N).
  3. RECORD provenance in tree/gml/_enrichment.json under a new top-level
     `enum_canon` section (the existing enrichment reverse map is NEVER
     rewritten): engine identity, timestamp, counts, and per-file
     sha256 pre/post pairs.
  4. VERIFY byte-identity of untouched files: every file the transform left
     unchanged must hash identically before and after the write pass — a
     mismatch means the pass touched bytes it did not record.

Crash/rerun discipline (this host probabilistically SIGKILLs bulk corpus
scans — see the weather note in enums.py): provenance INTENT is written
BEFORE any corpus file. A killed run therefore leaves either (a) nothing
written at all, or (b) intent-provenance plus a prefix of transformed files.
A rerun keeps existing provenance entries whose post-hash already matches the
live bytes (canon output is a fixed point — already-transformed files do not
re-transform) and completes the rest, so provenance converges to complete
across any number of partial runs. Writes are atomic replace-writes
(temp+rename, never truncate-in-place — tree files may hardlink decompiled/
extraction artifacts and in-place mutation corrupts them through the shared
inode).

Usage:
  python3 tools/yypgen/apply_enum_canon.py [--gml DIR] [--dry-run] [--attempts N]

Library:
  apply_enum_canon(gml_dir, repo_root=..., dry_run=False) -> report dict
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import enums as canon_mod  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))
DECLS_NAME = "gml_GlobalScript_enum_decls.gml"
ENGINE_ID = "tools/yypgen/apply_enum_canon.py+enums.py"


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def replace_write_bytes(path, data):
    """Atomic replace-write: temp file + rename, NEVER truncate-in-place.
    Tree files may hardlink decompiled/ extraction artifacts; in-place
    mutation would corrupt extraction provenance through the shared inode
    (treebuilder/enrich.py learned this the hard way 2026-11-27)."""
    dirn = os.path.dirname(path)
    tmp = os.path.join(dirn, ".enumcanon-tmp-" + os.path.basename(path))
    with open(tmp, "wb") as f:
        f.write(data)
    if os.path.lexists(path):
        os.remove(path)
    os.rename(tmp, path)


def git_head(repo_root):
    try:
        out = subprocess.run(["git", "rev-parse", "--short", "HEAD"],
                             cwd=repo_root, capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return out.stdout.strip()
    except Exception:
        pass
    return None


def engine_version():
    """Engine identity: sha256 of both source files + the git HEAD they run under."""
    parts = {}
    for path, key in ((os.path.join(HERE, "enums.py"), "enums_sha256"),
                      (os.path.abspath(__file__), "apply_sha256")):
        try:
            with open(path, "rb") as f:
                parts[key] = sha256(f.read())
        except OSError:
            parts[key] = None
    parts["git_head"] = git_head(REPO)
    return parts


def load_enrichment_map(gml_dir):
    map_path = os.path.join(gml_dir, "_enrichment.json")
    if os.path.isfile(map_path):
        with open(map_path, "rb") as f:
            raw = f.read()
        return json.loads(raw.decode("utf-8")), map_path
    return {"version": 1, "files": {}}, map_path


def write_enrichment_map(map_path, emap):
    payload = json.dumps(emap, indent=1).encode("utf-8")
    if not os.path.isfile(map_path) or open(map_path, "rb").read() != payload:
        replace_write_bytes(map_path, payload)


def apply_enum_canon(gml_dir, repo_root=REPO, dry_run=False, out=None):
    """Transform tree/gml in place. Returns the report dict."""
    out = out if out is not None else sys.stdout
    report = {"dry_run": dry_run, "gml_dir": gml_dir}

    canon_mod.reset_synthesized()
    emap, map_path = load_enrichment_map(gml_dir)
    prior = emap.get("enum_canon") or {}
    prior_files = prior.get("files", {})

    # ------------------------------------------------------------------
    # phase 1: scan + transform in memory (zero writes)
    # ------------------------------------------------------------------
    names = sorted(f for f in os.listdir(gml_dir) if f.endswith(".gml"))
    if len(names) < 1000:
        print(f"WARNING: only {len(names)} .gml files in {gml_dir} — "
              "is this the real corpus?", file=out)

    pre_hashes = {}        # name -> sha256 of pre-pass bytes (ALL files)
    transforms = {}        # name -> (pre_bytes, post_bytes, resolutions)
    already_done = {}      # name -> prior provenance entry still valid
    total_subs = 0
    per_rule = {}
    stripped_blocks = 0

    for name in names:
        if name == DECLS_NAME:
            continue  # synthesized by this pass; never an input
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            pre = f.read()
        pre_hashes[name] = sha256(pre)
        text = pre.decode("utf-8", errors="replace")
        new_text, resolutions = canon_mod.canonicalize_enums(text, name)
        if new_text == text:
            # fixed point: either never enum-bearing, or already transformed
            # by a prior (partial) run — the latter keeps its provenance entry.
            entry = prior_files.get(name)
            if entry and entry.get("sha256_post") == pre_hashes[name]:
                already_done[name] = entry
            continue
        post = new_text.encode("utf-8")
        # per-file idempotency insurance: canon output must be a fixed point
        recheck, _ = canon_mod.canonicalize_enums(new_text, name)
        if recheck != new_text:
            raise RuntimeError(f"canonicalize_enums is not a fixed point on its own "
                               f"output for {name} — engine defect, refusing to write")
        subs = 0
        file_rules = {}
        file_stripped = 0
        for r in resolutions:
            if r.rule == "decl-strip":
                stripped_blocks += 1
                file_stripped += 1
            else:
                subs += 1
                file_rules[r.rule] = file_rules.get(r.rule, 0) + 1
                per_rule[r.rule] = per_rule.get(r.rule, 0) + 1
        total_subs += subs
        transforms[name] = (pre, post, {"substitutions": subs, "stripped_blocks": file_stripped,
                                        "per_rule": file_rules})

    n_transformed = len(transforms) + len(already_done)
    report.update({
        "files_scanned": len(pre_hashes),
        "files_transformed": n_transformed,
        "files_transformed_this_run": len(transforms),
        "files_already_canonical": len(already_done),
        "stripped_blocks": stripped_blocks,
        "substitutions": total_subs,
        "per_rule": dict(per_rule),
    })

    print(f"scan: {len(pre_hashes)} files, {len(transforms)} to transform now, "
          f"{len(already_done)} already canonical from prior runs", file=out)

    if dry_run:
        report["distinct_unknowns"] = sorted(canon_mod._SYNTHESIZED)
        print(f"dry-run: would write {len(transforms)} files + decls + provenance; "
              f"unknowns synthesized: {sorted(canon_mod._SYNTHESIZED)}", file=out)
        return report

    # ------------------------------------------------------------------
    # phase 2: provenance INTENT first (crash-safe ordering) — a kill after
    # this point leaves completable state, a kill before it leaves nothing.
    # ------------------------------------------------------------------
    files_prov = dict(already_done)
    for name, (pre, post, detail) in transforms.items():
        entry = {
            "sha256_pre": sha256(pre),
            "sha256_post": sha256(post),
        }
        entry.update(detail)
        files_prov[name] = entry
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    pure_reverify = (not transforms) and prior_files and \
        all(files_prov.get(k) == v for k, v in prior_files.items())
    if pure_reverify:
        # Nothing to apply: every prior provenance entry still matches the live
        # bytes and the corpus is a canon fixed point. Preserve the original
        # application record exactly — rewriting it would degrade the counts
        # (nothing re-transforms on a canonical corpus, so a fresh count is all
        # zeros) and falsify the history. Journal the re-verification instead.
        prov = prior
        reverifs = prov.setdefault("reverifications", [])
        reverifs.append(now_iso)
        emap["enum_canon"] = prov
        write_enrichment_map(map_path, emap)
        print(f"pure re-verification rerun: {len(files_prov)} prior entries still valid, "
              "original provenance preserved", file=out)
    else:
        # Totals derive from the union of per-file records (carried entries
        # included), so completing a partially-applied corpus converges to the
        # exact full-application numbers regardless of how many runs it took.
        union_subs = 0
        union_stripped = 0
        union_rules = {}
        for entry in files_prov.values():
            union_subs += entry.get("substitutions", 0)
            union_stripped += entry.get("stripped_blocks", 0)
            for rule, cnt in (entry.get("per_rule") or {}).items():
                union_rules[rule] = union_rules.get(rule, 0) + cnt
        prov = {
            "engine": ENGINE_ID,
            "engine_version": engine_version(),
            "applied_at": now_iso,
            "status": "applying",
            "counts": {
                "files_scanned": len(pre_hashes),
                "files_transformed": len(files_prov),
                "stripped_blocks": union_stripped,
                "substitutions": union_subs,
                "per_rule": dict(union_rules),
            },
            "files": files_prov,
        }
        emap["enum_canon"] = prov
        write_enrichment_map(map_path, emap)
        print(f"provenance intent written ({len(files_prov)} file entries)", file=out)

    # ------------------------------------------------------------------
    # phase 3: write transformed files atomically
    # ------------------------------------------------------------------
    written = 0
    for name in sorted(transforms):
        pre, post, detail = transforms[name]
        replace_write_bytes(os.path.join(gml_dir, name), post)
        written += 1
    print(f"wrote {written} transformed files (atomic replace-write)", file=out)

    # ------------------------------------------------------------------
    # phase 4: canonical decls file — unknownvalue members derive from the
    # POST-TRANSFORM corpus references (self-healing: exact regardless of
    # how many partial runs it took), unioned with the synthesis registry.
    # ------------------------------------------------------------------
    unknown_refs = set(canon_mod._SYNTHESIZED)
    for name in names:
        if name == DECLS_NAME:
            continue
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        if name in transforms:
            final_text = transforms[name][1].decode("utf-8")
        elif name in already_done:
            with open(path, "rb") as f:
                final_text = f.read().decode("utf-8", errors="replace")
        else:
            continue  # untouched files never reference unknownvalue (they never did)
        for m in re.finditer(r"\bunknownvalue\.unknown_(\d+)\b", final_text):
            unknown_refs.add(int(m.group(1)))
    canon_mod._SYNTHESIZED.update(unknown_refs)
    decls_text = canon_mod.write_canonical_decls()
    decls_bytes = decls_text.encode("utf-8")
    decls_path = os.path.join(gml_dir, DECLS_NAME)
    if not os.path.isfile(decls_path) or open(decls_path, "rb").read() != decls_bytes:
        replace_write_bytes(decls_path, decls_bytes)
    distinct_unknowns = sorted(unknown_refs)
    print(f"canonical decls written: {DECLS_NAME} ({len(decls_bytes)} bytes, "
          f"{len(distinct_unknowns)} unknownvalue members {distinct_unknowns})", file=out)

    # ------------------------------------------------------------------
    # phase 5: byte-identity verification of untouched files — re-hash every
    # file the pass did NOT transform and compare against the pre-pass scan.
    # ------------------------------------------------------------------
    violated = []
    for name in names:
        if name == DECLS_NAME or name in transforms or name in already_done:
            continue
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            now = sha256(f.read())
        if now != pre_hashes[name]:
            violated.append(name)
    report["untouched_files_verified"] = len(pre_hashes) - len(transforms) - len(already_done)
    report["untouched_violations"] = violated
    if violated:
        print(f"BYTE-IDENTITY VIOLATION: {len(violated)} untouched files changed "
              f"(first: {violated[0]})", file=out)
    else:
        print(f"byte-identity verified: {report['untouched_files_verified']} untouched files "
              "hash-identical pre/post pass", file=out)

    # inode topology: no written file may share an inode with decompiled/
    entries_dir = os.path.join(repo_root, "decompiled", "code", "CodeEntries")
    inode_violations = []
    for name in sorted(transforms):
        src = os.path.join(entries_dir, name)
        dst = os.path.join(gml_dir, name)
        if os.path.isfile(src) and os.path.isfile(dst) and os.path.samefile(dst, src):
            inode_violations.append(name)
    report["inode_violations"] = inode_violations
    if inode_violations:
        print(f"INODE VIOLATION: {len(inode_violations)} written files share an inode with "
              f"decompiled/ (first: {inode_violations[0]})", file=out)

    # ------------------------------------------------------------------
    # phase 6: finalize provenance
    # ------------------------------------------------------------------
    prov["status"] = "applied" if not violated and not inode_violations else "applied-with-violations"
    prov["counts"]["distinct_unknowns"] = distinct_unknowns
    prov["counts"]["untouched_verified"] = report["untouched_files_verified"]
    prov["counts"]["untouched_violations"] = len(violated)
    prov["counts"]["inode_violations"] = len(inode_violations)
    emap["enum_canon"] = prov
    write_enrichment_map(map_path, emap)
    print(f"provenance finalized: status={prov['status']}", file=out)

    report["distinct_unknowns"] = distinct_unknowns
    report["status"] = prov["status"]
    return report


def _worker_main(gml_dir, dry_run):
    report = apply_enum_canon(gml_dir, dry_run=dry_run)
    if report.get("untouched_violations") or report.get("inode_violations"):
        return 1
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--gml", default=os.path.join(REPO, "tree", "gml"))
    ap.add_argument("--dry-run", action="store_true",
                    help="scan and report only — zero writes")
    ap.add_argument("--worker", action="store_true",
                    help="internal: run in-process (parent retries on kill)")
    ap.add_argument("--attempts", type=int, default=4,
                    help="worker attempts before giving up (weather-proofing)")
    args = ap.parse_args()

    if args.worker:
        return _worker_main(args.gml, args.dry_run)

    # Weather-proofing: identical discipline to enums.py — the bulk corpus scan
    # is probabilistically SIGKILLed on this host when run as a fresh bash
    # process. The parent performs no bulk reads and respawns the worker; the
    # write pass is crash-safe across partial runs by construction (provenance
    # intent is written before any corpus file, canon output is a fixed point).
    for attempt in range(1, max(1, args.attempts) + 1):
        cmd = [sys.executable, os.path.abspath(__file__), "--worker", "--gml", args.gml]
        if args.dry_run:
            cmd.append("--dry-run")
        rc = subprocess.call(cmd)
        if rc >= 0:
            if attempt > 1:
                print(f"(apply succeeded on attempt {attempt})")
            return rc
        print(f"(apply worker killed, rc={rc} — retrying, attempt {attempt}/{args.attempts}; "
              "partial state is self-healing)", file=sys.stderr)
    print("apply worker killed on every attempt — rerun later (external memory pressure)",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
