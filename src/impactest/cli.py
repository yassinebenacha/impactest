"""impactest command line interface."""
from __future__ import annotations

import argparse
import glob
import os
import sys
from pathlib import Path

from .diff import status_from_git, status_from_unified_diff
from .flake import load_histories, quarantine, score, to_json as flake_json, to_node_id, to_table

__all__ = ["main", "to_node_id"]  # to_node_id lives in flake.py; kept importable here
from .select import list_test_files, select_tests


def _root_relative(path: str, root: Path) -> str:
    """A --files entry as a posix path relative to --root ("../" when outside it)."""
    if os.sep == "\\":
        path = path.replace("\\", "/")
    candidate = Path(path)
    if not candidate.is_absolute():
        return path
    try:
        rel = os.path.relpath(candidate.resolve(), root.resolve())
    except ValueError:  # another drive on Windows
        return path
    return rel.replace(os.sep, "/")


def _cmd_select(args: argparse.Namespace) -> int:
    root = Path(args.root)
    statuses: dict[str, str] = {}
    if args.files:
        changed = [_root_relative(f, root) for f in args.files]
    elif args.diff_file:
        pairs = status_from_unified_diff(Path(args.diff_file).read_text(encoding="utf-8"))
        changed = [p for _st, p in pairs]
        statuses = {p: st for st, p in pairs}
    else:
        try:
            pairs = status_from_git(root, args.base)
        except Exception as exc:
            print(f"error: could not get changed files from git: {exc}", file=sys.stderr)
            return 2
        changed = [p for _st, p in pairs]
        statuses = {p: st for st, p in pairs}
    if not changed:
        print("no changed files detected", file=sys.stderr)
        return 1

    sel = select_tests(root, changed, ignore_noncode=args.ignore_noncode, statuses=statuses)

    if args.llm_narrow and sel.run_all and sel.unmapped and not any(
        not r.startswith("unmapped changes") for r in sel.reasons_all
    ):
        # The full run was caused ONLY by unmapped files: let the LLM try to map them.
        try:
            from .llm import suggest_tests

            extra = suggest_tests(sel.unmapped, list_test_files(root))
            if not extra:
                # Nothing usable came back: keep the safe fallback rather than
                # reporting an empty selection that a JSON consumer would obey.
                print(
                    "warning: the model suggested no tests for the unmapped changes; "
                    "keeping the full-run fallback",
                    file=sys.stderr,
                )
            else:
                for t in extra:
                    sel.add(t, "suggested by LLM for unmapped changes (heuristic)")
                sel.run_all = False
                sel.llm_narrowed = True
                sel.reasons_all = [
                    "LLM narrow mode: unmapped changes were mapped heuristically; "
                    "the full-suite fallback was disabled by --llm-narrow"
                ]
        except Exception as exc:  # never let the LLM break the safe fallback
            print(f"warning: LLM narrow failed, keeping full-run fallback: {exc}", file=sys.stderr)

    for warning in sel.warnings:
        print(f"warning: {warning}", file=sys.stderr)

    if args.format == "json":
        print(sel.to_json())
    elif args.format == "pytest":
        # pytest with no path arguments runs everything, which is exactly the
        # run_all case; so run_all prints nothing on purpose.
        if not sel.run_all:
            print(" ".join(sel.test_paths))
    else:
        if sel.run_all:
            print("RUN ALL TESTS")
            for r in sel.reasons_all:
                print(f"  reason: {r}")
        if sel.tests:
            print(f"selected {len(sel.tests)} test file(s):")
            for t in sel.test_paths:
                print(f"  {t}")
                if args.explain:
                    for reason in sel.tests[t]:
                        print(f"      - {reason}")
        if sel.ignored and args.explain:
            print(f"ignored {len(sel.ignored)} doc/non-code file(s)")
        if not sel.run_all and not sel.tests:
            print("no tests impacted")
    return 0


def _cmd_flake(args: argparse.Namespace) -> int:
    paths: list[Path] = []
    for pattern in args.xml:
        matches = glob.glob(pattern, recursive=True)
        if not matches and os.path.isfile(pattern):  # a name glob reads as a pattern
            matches = [pattern]
        paths.extend(Path(m) for m in matches)
    if not paths:
        print("error: no JUnit XML files matched", file=sys.stderr)
        return 2
    messages: list[str] = []
    hist = load_histories(paths, messages)
    for message in messages:
        print(f"warning: {message}", file=sys.stderr)
    skipped = sum(1 for m in messages if m.startswith("skipped "))
    if skipped and skipped == len({p.resolve() for p in paths}):
        print("error: none of the JUnit XML files could be read", file=sys.stderr)
        return 2
    rows = score(hist, min_runs=args.min_runs)
    if args.quarantine:
        # stdout carries node ids only, so it can be piped into --deselect.
        nodeids, held = quarantine(rows)
        for n in nodeids:
            print(n)
        for n in held:
            print(f"note: not quarantining {n}: flaky, but its latest run failed; "
                  "check it is not a new regression", file=sys.stderr)
        if not nodeids:
            print("note: no flaky tests to quarantine", file=sys.stderr)
        return 0
    print(flake_json(rows) if args.json else to_table(rows))
    return 0


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(
        prog="impactest",
        description="Impact-based test selection and flaky-test detection for Python CI.",
    )
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__import__('impactest').__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("select", help="select tests impacted by a change")
    s.add_argument("--root", default=".", help="repository root (default: .)")
    s.add_argument("--base", default="HEAD", help="git ref to diff against (default: HEAD)")
    s.add_argument("--diff-file", help="read a unified diff file instead of running git")
    s.add_argument("--files", nargs="*", help="explicit list of changed files")
    s.add_argument("--format", choices=["list", "pytest", "json"], default="list")
    s.add_argument("--explain", action="store_true", help="show why each test was selected")
    s.add_argument("--ignore-noncode", action="store_true",
                   help="do not widen to a full run for unmapped data/config changes")
    s.add_argument("--llm-narrow", action="store_true",
                   help="let an LLM map otherwise-unmapped changes to tests instead of "
                        "running everything (heuristic; needs IMPACTEST_LLM_API_KEY)")
    s.set_defaults(func=_cmd_select)

    f = sub.add_parser("flake", help="score test flakiness from JUnit XML history")
    f.add_argument("xml", nargs="+",
                   help="JUnit XML files or glob patterns, one file per run; runs are "
                        "ordered by the report timestamp, then file modification time")
    f.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    f.add_argument("--min-runs", type=int, default=2,
                   help="minimum runs before classifying (default: 2)")
    f.add_argument("--quarantine", action="store_true",
                   help="print pytest node ids of flaky tests, one per line, for use "
                        "with 'pytest --deselect'; tests whose latest run failed are "
                        "never listed")
    f.set_defaults(func=_cmd_flake)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
