#!/usr/bin/env python3
"""build_app — the end-to-end pipeline driver: generate -> compile -> collect.

Chains Task 3's generate.build() (yyp/ regeneration is deterministic and
cheap relative to a compile), the Igor compile driver, and the packaging
pipeline. Produces the signed `Void Stranger.app` path up to — not including
— boot verification (Task 7's job).

Usage:
  python3 tools/yypgen/build_app.py [--skip-generate] [--project DIR]
                                    [--work DIR] [--name void_stranger]
                                    [--timeout 900]
Writes <work>/build-report.json and prints the verdict lines. Exit 0 on
success (compile verdict green AND signed artifact produced AND zero unmapped
generation entries — unmapped content failing fast before the compile),
1 otherwise.

Detachment: designed to be launched itself as a background process
(start_new_session / launchd) — the compile inside is additionally detached
by igor.compile_async, so either layer surviving is enough for the artifact.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import generate  # noqa: E402
import igor  # noqa: E402
import package  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_pipeline(project_dir=None, work_dir=None, name="void_stranger",
                 skip_generate=False, timeout=900, platform="mac",
                 generate_fn=None, compile_fn=None, collect_fn=None):
    """generate -> compile -> collect. Returns the pipeline report dict:

      success, app_path, generate_report, compile_report, error, duration_s

    The three step callables are injectable for tests. Failure short-circuits:
    a red compile verdict never reaches packaging."""
    started = time.time()
    project_dir = project_dir or os.path.join(REPO, "yyp")
    work_dir = work_dir or igor.default_work_dir()
    backend = igor.get_backend(platform)
    generate_fn = generate_fn or (lambda outdir=None:
                                  generate.build(outdir=outdir, platforms=(platform,)))
    compile_fn = compile_fn or (lambda pd, work_dir=None, **kw:
                                igor.compile(pd, work_dir=work_dir, timeout=timeout,
                                             backend=backend))
    if platform == "mac":
        collect_fn = collect_fn or (lambda name="void_stranger", **kw:
                                    package.collect_and_sign(name=name, **kw))
    else:
        collect_fn = collect_fn or (lambda name="void_stranger", **kw:
                                    package.collect_generic(name=name, platform=platform, **kw))

    report = {
        "success": False,
        "app_path": None,
        "generate_report": None,
        "compile_report": None,
        "error": None,
        "project_dir": project_dir,
        "work_dir": work_dir,
    }

    gen_report = None
    if not skip_generate:
        gen_report = generate_fn(outdir=project_dir)
    report["generate_report"] = gen_report

    # final-fixwave M1: a generation report carrying unmapped entries means
    # tree content failed to map into the project — content silently absent
    # from the artifact. That is a correctness defect, never a warning: the
    # pipeline FAILS FAST before the compile (a compile of incomplete content
    # is wasted minutes, and the compile verdict cannot see the loss — the
    # compiler compiles what it is given). skip_generate bypasses generation
    # entirely, so no report exists to judge (documented semantics).
    unmapped = (gen_report or {}).get("unmapped") or []
    if unmapped:
        report["unmapped_count"] = len(unmapped)
        report["error"] = (
            "generation produced %d unmapped entr%s — content silently absent "
            "from the artifact; refusing to compile incomplete input. First: %s"
            % (len(unmapped), "y" if len(unmapped) == 1 else "ies", unmapped[0]))
        report["duration_s"] = time.time() - started
        return report

    compile_report = compile_fn(project_dir, work_dir=work_dir)
    report["compile_report"] = (
        compile_report.to_dict() if hasattr(compile_report, "to_dict")
        else {"success": getattr(compile_report, "success", None)})

    if not compile_report.success:
        report["error"] = "compile verdict red: %d gml errors, %d other errors — log %s" % (
            len(getattr(compile_report, "gml_errors", []) or []),
            len(getattr(compile_report, "other_errors", []) or []),
            getattr(compile_report, "log_path", None))
        report["duration_s"] = time.time() - started
        return report

    try:
        app_path = collect_fn(name=name, project_dir=project_dir)
    except Exception as exc:
        report["error"] = "packaging failed: %r" % exc
        report["duration_s"] = time.time() - started
        return report

    report["app_path"] = app_path
    report["success"] = True
    report["duration_s"] = time.time() - started
    return report


def main(argv):
    parser = argparse.ArgumentParser(description="generate -> compile -> collect pipeline")
    parser.add_argument("--project", default=os.path.join(REPO, "yyp"))
    parser.add_argument("--work", default=igor.default_work_dir())
    parser.add_argument("--name", default="void_stranger")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--skip-generate", action="store_true",
                        help="reuse the existing yyp/ tree instead of regenerating")
    parser.add_argument("--platform", default="mac",
                        choices=sorted(igor.BACKENDS),
                        help="compile target backend; non-mac backends are "
                             "best-effort pending phase-5 host probes")
    args = parser.parse_args(argv[1:])

    args.work = os.path.abspath(os.path.expanduser(args.work))
    os.makedirs(args.work, exist_ok=True)
    print("[build_app] pipeline start project=%s work=%s" % (args.project, args.work))
    sys.stdout.flush()

    report = run_pipeline(project_dir=args.project, work_dir=args.work,
                          name=args.name, skip_generate=args.skip_generate,
                          timeout=args.timeout, platform=args.platform)

    report_path = os.path.join(args.work, "build-report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")

    if report["success"]:
        print("[build_app] SUCCESS signed app: %s" % report["app_path"])
        print("[build_app] report: %s" % report_path)
        return 0
    print("[build_app] FAILED: %s" % report["error"])
    cr = report.get("compile_report") or {}
    for e in (cr.get("gml_errors") or [])[:10]:
        comp = e.get("component") if isinstance(e, dict) else str(e)
        line = e.get("line") if isinstance(e, dict) else ""
        msg = e.get("message") if isinstance(e, dict) else ""
        print("[build_app]   gml %s(%s) : %s" % (comp, line, msg))
    for e in (cr.get("other_errors") or [])[:10]:
        print("[build_app]   other %s" % e)
    print("[build_app] report: %s" % report_path)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
