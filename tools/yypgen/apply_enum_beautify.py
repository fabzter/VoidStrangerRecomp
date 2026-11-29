#!/usr/bin/env python3
"""Apply enum beautification to the canonical tree/gml corpus — phase-3 yyp task 9.

The final code-quality pass over the unknownvalue residue the enum canon left
in place. Consumes the evidence tables in tools/yypgen/enums.py
(BEAUTIFY_TABLES / beautify_family / beautify_line_family — derivation chain
in docs/enum-analysis.md §6) and rewrites tree/gml in place:

  1. PROMOTE every promotable `unknownvalue.unknown_N` reference to the
     semantic family member the evidence places — `battlestate`,
     `bstate`, `courtstate`, `fstate`, `e5state`, `tstate` — one independent
     small-int state machine per family, integer identity guaranteed by
     construction (enums compile to bare integers; the rewrite is
     semantics-neutral and the data.win differential + boot gates prove it).
  2. PRESERVE the permanent residue exactly: testtest's `with(all)` e_state
     broadcasts (unknown_5 x7, unknown_10 x1) and the menu's dead special-row
     payload (unknown_9 x1) stay `unknownvalue.unknown_N` — conservative
     cases stay unknown, documented, never force-fit.
  3. REWRITE the canonical decls file via enums.write_beautified_decls():
     the original six families byte-identical, unknownvalue slimmed to the
     residue members {5, 9, 10}, the six semantic families appended.
  4. RECORD provenance in tree/gml/_enrichment.json under `enum_beautify`
     (layered on top of `enum_canon`, never rewriting it): engine identity,
     timestamp, counts, per-file sha256 pre/post pairs.

Fail-closed discipline: before ANY write, the pass validates every scanned
unknownvalue reference against classification + residue context. Any
reference that is neither classified nor documented residue aborts the run
with zero files written — a half-renamed tree is never committed to disk.
The same crash/rerun and atomic replace-write discipline as
apply_enum_canon.py applies (provenance intent first, temp+rename writes,
inode independence of decompiled/, fixed-point reruns converge).

INTEGER-IDENTITY self-check: every substitution replaces unknownvalue.unknown_N
with a member declared as exactly N in its family table. The pass asserts this
per substitution and refuses to write on violation.

Usage:
  python3 tools/yypgen/apply_enum_beautify.py [--gml DIR] [--dry-run] [--attempts N]

Library:
  apply_enum_beautify(gml_dir, dry_run=False) -> report dict
  beautify_text(text, filename) -> (new_text, substitutions)
      substitutions: list of (value, family, member) per promoted reference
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
ENGINE_ID = "tools/yypgen/apply_enum_beautify.py+enums.py"

USE_RE = re.compile(r"\bunknownvalue\.unknown_(\d+)\b")

# Documented residue files (enum-analysis §6): testtest's Step event carries
# the e_state broadcasts (its `state` lines are tstate — line-level split via
# beautify_line_family), the menu's Create carries the dead payload row.
RESIDUE_FILE_KIND = {
    "gml_Object_obj_player_testtest_Step_0.gml": "e_state",
    "gml_Object_obj_menu_Create_0.gml": "ds_menu_main",
}


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def replace_write_bytes(path, data):
    """Atomic replace-write: temp file + rename, NEVER truncate-in-place.
    Mirrors apply_enum_canon.py — tree files may hardlink decompiled/
    extraction artifacts."""
    dirn = os.path.dirname(path)
    tmp = os.path.join(dirn, ".enumbeautify-tmp-" + os.path.basename(path))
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


def beautify_text(text, filename):
    """Transform one file IN MEMORY: promote classifiable unknownvalue
    references, preserve documented residue. Returns (new_text, subs, errors)
    where subs is a list of dicts {value, family, member} and errors a list of
    fail-closed violations. No writes; a non-empty errors list means the file
    — and therefore the whole pass — must not be written."""
    masked = canon_mod.mask_strings(text)
    errors = []
    subs = []
    edits = []  # (start, end, replacement) against the ORIGINAL text
    for m in USE_RE.finditer(masked):
        v = int(m.group(1))
        line_start = masked.rfind("\n", 0, m.start()) + 1
        line_end = masked.find("\n", m.end())
        if line_end == -1:
            line_end = len(masked)
        line_text = masked[line_start:line_end]
        family = canon_mod.beautify_line_family(filename, line_text)
        if family is not None:
            member = canon_mod.BEAUTIFY_TABLES[family].get(v)
            if member is None:
                errors.append(
                    f"unknownvalue.unknown_{v} at byte {m.start()}: family {family} "
                    "has no member for value — evidence table incomplete")
                continue
            # integer identity: the replacement member MUST be declared as v
            repl = "%s.%s" % (family, member)
            edits.append((m.start(), m.end(), repl))
            subs.append({"value": v, "family": family, "member": member})
        else:
            # not classified — only acceptable inside the documented residue context
            kind = RESIDUE_FILE_KIND.get(filename)
            if v in canon_mod.RESIDUE_UNKNOWNVALUES and kind is not None and kind in line_text:
                continue  # documented permanent residue — stays unknownvalue
            errors.append(
                f"unknownvalue.unknown_{v} at byte {m.start()}: neither classified "
                "nor documented residue — fail-closed, refusing to write")
    if errors:
        return text, subs, errors
    # splice against the original text
    edits.sort(key=lambda e: e[0])
    out = []
    pos = 0
    for start, end, repl in edits:
        out.append(text[pos:start])
        out.append(repl)
        pos = end
    out.append(text[pos:])
    return "".join(out), subs, errors


def apply_enum_beautify(gml_dir, repo_root=REPO, dry_run=False, out=None):
    """Beautify tree/gml in place. Returns the report dict."""
    out = out if out is not None else sys.stdout
    report = {"dry_run": dry_run, "gml_dir": gml_dir}

    emap, map_path = load_enrichment_map(gml_dir)
    canon_prov = emap.get("enum_canon") or {}
    canon_files = canon_prov.get("files", {})
    prior = emap.get("enum_beautify") or {}
    prior_files = prior.get("files", {})

    # ------------------------------------------------------------------
    # phase 1: scan + transform in memory (zero writes), fail-closed
    # ------------------------------------------------------------------
    names = sorted(f for f in os.listdir(gml_dir) if f.endswith(".gml"))
    if len(names) < 1000:
        print(f"WARNING: only {len(names)} .gml files in {gml_dir} — "
              "is this the real corpus?", file=out)

    pre_hashes = {}
    transforms = {}     # name -> (pre_bytes, post_bytes, detail)
    already_done = {}
    all_errors = []
    total_subs = 0
    per_family = {}

    for name in names:
        if name == DECLS_NAME:
            continue
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        with open(path, "rb") as f:
            pre = f.read()
        pre_hashes[name] = sha256(pre)
        text = pre.decode("utf-8", errors="replace")
        if "unknownvalue" not in text:
            continue
        new_text, subs, errors = beautify_text(text, name)
        if errors:
            for e in errors:
                all_errors.append(f"{name}: {e}")
            continue
        if new_text == text:
            # fixed point — already beautified by a prior (partial) run, or
            # pure-residue file (testtest menu) whose residue stays verbatim.
            entry = prior_files.get(name)
            if entry and entry.get("sha256_post") == pre_hashes[name]:
                already_done[name] = entry
            continue
        # integer-identity self-check per substitution: the member must be the
        # table entry for EXACTLY the token's value (enums compile to bare
        # integers — this is the entire semantic-safety contract).
        for s in subs:
            rev = {m2: v2 for v2, m2 in canon_mod.BEAUTIFY_TABLES[s["family"]].items()}
            if rev.get(s["member"]) != s["value"]:
                all_errors.append(
                    f"{name}: integer-identity violation — {s['family']}.{s['member']} "
                    f"declared as {rev.get(s['member'])}, token was unknown_{s['value']}")
        if all_errors:
            continue
        post = new_text.encode("utf-8")
        recheck, _, recheck_errors = beautify_text(new_text, name)
        if recheck != new_text and not recheck_errors:
            raise RuntimeError(f"beautify_text is not a fixed point on its own output "
                               f"for {name} — engine defect, refusing to write")
        fams = {}
        for s in subs:
            fams[s["family"]] = fams.get(s["family"], 0) + 1
            per_family[s["family"]] = per_family.get(s["family"], 0) + 1
        total_subs += len(subs)
        transforms[name] = (pre, post, {"substitutions": len(subs), "per_family": fams})

    if all_errors:
        print(f"FAIL-CLOSED: {len(all_errors)} unclassified/non-residue references — "
              "ZERO files written:", file=out)
        for e in all_errors[:20]:
            print(f"  - {e}", file=out)
        report["errors"] = all_errors
        report["status"] = "refused"
        return report

    # layering invariant: every file we are about to transform must already be
    # in enum_canon provenance (unknownvalue tokens only exist where the canon
    # pass synthesized them — anything else means the corpus drifted from the
    # pipeline the provenance records).
    layering_violations = sorted(set(transforms) - set(canon_files))
    if layering_violations:
        print(f"FAIL-CLOSED: {len(layering_violations)} transform targets are NOT in "
              "enum_canon provenance (first: %s) — layering invariant broken, "
              "ZERO files written" % layering_violations[0], file=out)
        report["errors"] = ["layering violation: " + n for n in layering_violations]
        report["status"] = "refused"
        return report

    n_transformed = len(transforms) + len(already_done)
    report.update({
        "files_scanned": len(pre_hashes),
        "files_transformed": n_transformed,
        "files_transformed_this_run": len(transforms),
        "files_already_beautified": len(already_done),
        "substitutions": total_subs,
        "per_family": dict(per_family),
    })
    print(f"scan: {len(pre_hashes)} files, {len(transforms)} to transform now, "
          f"{len(already_done)} already beautified from prior runs, "
          f"{total_subs} substitutions", file=out)

    if dry_run:
        print(f"dry-run: would write {len(transforms)} files + decls + provenance; "
              f"per-family counts: {dict(per_family)}", file=out)
        return report

    # ------------------------------------------------------------------
    # phase 2: provenance INTENT first (crash-safe ordering)
    # ------------------------------------------------------------------
    files_prov = dict(already_done)
    for name, (pre, post, detail) in transforms.items():
        entry = {"sha256_pre": sha256(pre), "sha256_post": sha256(post)}
        entry.update(detail)
        files_prov[name] = entry
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    pure_reverify = (not transforms) and prior_files and \
        all(files_prov.get(k) == v for k, v in prior_files.items())
    if pure_reverify:
        prov = prior
        reverifs = prov.setdefault("reverifications", [])
        reverifs.append(now_iso)
        emap["enum_beautify"] = prov
        write_enrichment_map(map_path, emap)
        print(f"pure re-verification rerun: {len(files_prov)} prior entries still valid, "
              "original provenance preserved", file=out)
    else:
        union_subs = 0
        union_families = {}
        for entry in files_prov.values():
            union_subs += entry.get("substitutions", 0)
            for fam, cnt in (entry.get("per_family") or {}).items():
                union_families[fam] = union_families.get(fam, 0) + cnt
        prov = {
            "engine": ENGINE_ID,
            "engine_version": engine_version(),
            "applied_at": now_iso,
            "status": "applying",
            "counts": {
                "files_scanned": len(pre_hashes),
                "files_transformed": len(files_prov),
                "substitutions": union_subs,
                "per_family": dict(union_families),
            },
            "files": files_prov,
        }
        emap["enum_beautify"] = prov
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
    print(f"wrote {written} beautified files (atomic replace-write)", file=out)

    # ------------------------------------------------------------------
    # phase 4: canonical decls — post-transform residue scan (self-healing)
    # validates the slimmed unknownvalue membership before writing.
    # ------------------------------------------------------------------
    residue_refs = set()
    leftover_errors = []
    for name in names:
        if name == DECLS_NAME:
            continue
        path = os.path.join(gml_dir, name)
        if not os.path.isfile(path):
            continue
        if name in transforms:
            final_text = transforms[name][1].decode("utf-8")
        elif name in already_done or "unknownvalue" in open(path, encoding="utf-8",
                                                           errors="replace").read():
            with open(path, "rb") as f:
                final_text = f.read().decode("utf-8", errors="replace")
        else:
            continue
        masked = canon_mod.mask_strings(final_text)
        for m in USE_RE.finditer(masked):
            v = int(m.group(1))
            if v in canon_mod.RESIDUE_UNKNOWNVALUES:
                residue_refs.add(v)
            else:
                leftover_errors.append(f"{name}: unknownvalue.unknown_{v} survived the pass")
    if residue_refs != set(canon_mod.RESIDUE_UNKNOWNVALUES):
        leftover_errors.append(
            f"post-pass residue set {sorted(residue_refs)} != documented "
            f"{sorted(canon_mod.RESIDUE_UNKNOWNVALUES)} — the pass corrupted the residue")
    if leftover_errors:
        # the decls write is withheld; corpus files already written stay consistent
        # because their references still resolve against the PREVIOUS decls file
        # (unknownvalue members were a superset — every surviving reference still
        # declared). Report loudly; rerun after fixing the evidence tables.
        print(f"RESIDUE VERIFICATION FAILED ({len(leftover_errors)} problems) — decls file "
              "NOT rewritten:", file=out)
        for e in leftover_errors[:10]:
            print(f"  - {e}", file=out)
        report["errors"] = leftover_errors
        report["status"] = "residue-violation"
        return report

    decls_text = canon_mod.write_beautified_decls()
    decls_bytes = decls_text.encode("utf-8")
    decls_path = os.path.join(gml_dir, DECLS_NAME)
    if not os.path.isfile(decls_path) or open(decls_path, "rb").read() != decls_bytes:
        replace_write_bytes(decls_path, decls_bytes)
    print(f"canonical decls rewritten: {DECLS_NAME} ({len(decls_bytes)} bytes, "
          f"unknownvalue slimmed to {sorted(canon_mod.RESIDUE_UNKNOWNVALUES)}, "
          f"{len(canon_mod.BEAUTIFY_FAMILY_ORDER)} semantic families appended)", file=out)

    # ------------------------------------------------------------------
    # phase 5: byte-identity verification of untouched files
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
    prov["counts"]["residue_values"] = sorted(canon_mod.RESIDUE_UNKNOWNVALUES)
    prov["counts"]["untouched_verified"] = report["untouched_files_verified"]
    prov["counts"]["untouched_violations"] = len(violated)
    prov["counts"]["inode_violations"] = len(inode_violations)
    emap["enum_beautify"] = prov
    write_enrichment_map(map_path, emap)
    print(f"provenance finalized: status={prov['status']}", file=out)

    report["status"] = prov["status"]
    return report


def _worker_main(gml_dir, dry_run):
    report = apply_enum_beautify(gml_dir, dry_run=dry_run)
    if report.get("status") in ("refused", "residue-violation"):
        return 1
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

    # Weather-proofing: identical discipline to apply_enum_canon.py — bulk
    # corpus scans are probabilistically SIGKILLed on this host in fresh
    # processes; the parent respawns the worker and partial state converges.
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
