"""impactest command line interface."""
from __future__ import annotations

import argparse
import glob
import importlib.util
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .diff import GitError, status_from_git, status_from_unified_diff
from .flake import load_histories, quarantine, score, to_json as flake_json, to_node_id, to_table
from .select import Selection, list_test_files, select_tests

__all__ = ["main", "to_node_id"]  # to_node_id lives in flake.py; kept importable here

EXIT_OK = 0
EXIT_NO_CHANGES = 1
EXIT_ERROR = 2

EXIT_CODES = """\
exit codes:
  0  success (for run: pytest passed, or no test was impacted)
  1  select: no changed files were found
  2  error: invalid arguments, a git failure, or unreadable input
  run otherwise exits with pytest's own exit code.
"""


class CliError(Exception):
    """A problem to report to the user: printed as 'error: ...', exit code 2."""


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


def _read_changes(args: argparse.Namespace, root: Path) -> "tuple[list[str], dict[str, str]]":
    """Changed paths (relative to root) and their git status letters, if known."""
    if args.files is not None:
        return [_root_relative(f, root) for f in args.files], {}
    if args.diff_file:
        try:
            text = Path(args.diff_file).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CliError(f"cannot read diff file {args.diff_file}: {exc.strerror or exc}") from None
        pairs = status_from_unified_diff(text)
        if not pairs and text.strip():
            raise CliError(f"{args.diff_file} has no 'diff --git' sections; impactest reads "
                           "git-style diffs, such as the output of 'git diff'")
    else:
        try:
            pairs = status_from_git(root, args.base or "HEAD")
        except (GitError, ValueError) as exc:
            raise CliError(f"could not get changed files from git: {exc}") from None
    return [p for _status, p in pairs], {p: status for status, p in pairs}


def _llm_narrow(sel: Selection, root: Path) -> None:
    """Let the LLM map unmapped changes, when they alone caused the full run."""
    if not (sel.run_all and sel.unmapped
            and all(r.startswith("unmapped changes") for r in sel.reasons_all)):
        return
    try:
        from .llm import suggest_tests

        extra = suggest_tests(sel.unmapped, list_test_files(root))
    except Exception as exc:  # never let the LLM break the safe fallback
        sel.warnings.append(f"LLM narrow failed, keeping the full-run fallback: {exc}")
        return
    if not extra:
        # Nothing usable came back: keep the safe fallback rather than
        # reporting an empty selection that a JSON consumer would obey.
        sel.warnings.append("the model suggested no tests for the unmapped changes; "
                            "keeping the full-run fallback")
        return
    for t in extra:
        sel.add(t, "suggested by LLM for unmapped changes (heuristic)")
    sel.run_all = False
    sel.llm_narrowed = True
    sel.reasons_all = [
        "LLM narrow mode: unmapped changes were mapped heuristically; "
        "the full-suite fallback was disabled by --llm-narrow"
    ]


def _selection(args: argparse.Namespace) -> "Selection | None":
    """The selection for the change the arguments describe; None if nothing changed."""
    root = Path(args.root)
    if not root.is_dir():
        raise CliError(f"--root {args.root} is not a directory")
    changed, statuses = _read_changes(args, root)
    if not changed:
        return None
    sel = select_tests(root, changed, ignore_noncode=args.ignore_noncode, statuses=statuses)
    if args.llm_narrow:
        _llm_narrow(sel, root)
    for warning in sel.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return sel


def _cmd_select(args: argparse.Namespace) -> int:
    sel = _selection(args)
    if sel is None:
        print("no changed files detected", file=sys.stderr)
        return EXIT_NO_CHANGES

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
        _print_outside_testpaths(sel, args.explain, sys.stdout)
    return EXIT_OK


def _print_outside_testpaths(sel: Selection, explain: bool, stream) -> None:
    if not sel.outside_testpaths:
        return
    print(f"left out {len(sel.outside_testpaths)} impacted test file(s) outside "
          "testpaths (a plain pytest run does not collect them)", file=stream)
    if explain:
        for t in sorted(sel.outside_testpaths):
            print(f"  {t}", file=stream)


def _note(message: str) -> None:
    print(f"impactest: {message}", file=sys.stderr)


def _pytest_command() -> list[str]:
    """How to start pytest: this interpreter's pytest first, then one on PATH."""
    if importlib.util.find_spec("pytest") is not None:
        return [sys.executable, "-m", "pytest"]
    found = shutil.which("pytest")
    if found:
        return [found]
    raise CliError("pytest is not installed in this environment or on PATH")


def _cmd_run(args: argparse.Namespace) -> int:
    sel = _selection(args)
    targets: list[str] = []
    if sel is None:
        # Never pass without testing: no change found usually means a wrong --base.
        _note("no changed files detected; running the full test suite")
    elif sel.run_all:
        _note("running the full test suite:")
        for reason in sel.reasons_all:
            _note(f"  reason: {reason}")
    elif sel.tests:
        _print_outside_testpaths(sel, args.explain, sys.stderr)
        _note(f"running {len(sel.tests)} test file(s) impacted by the change:")
        for t in sel.test_paths:
            _note(f"  {t}")
            if args.explain:
                for reason in sel.tests[t]:
                    _note(f"      - {reason}")
        targets = sel.test_paths
    else:
        _print_outside_testpaths(sel, args.explain, sys.stderr)
        _note("no tests are impacted by the change; nothing to run")
        return EXIT_OK
    command = _pytest_command() + targets + args.pytest_args
    _note("$ " + " ".join(shlex.quote(part) for part in command))
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        # pytest runs from --root: the selected paths are relative to it, and
        # with no paths pytest uses the project's testpaths from there.
        return subprocess.call(command, cwd=Path(args.root).resolve())
    except OSError as exc:
        raise CliError(f"could not start pytest: {exc}") from None


def _cmd_flake(args: argparse.Namespace) -> int:
    paths: list[Path] = []
    for pattern in args.xml:
        matches = glob.glob(pattern, recursive=True)
        if not matches and os.path.isfile(pattern):  # a name glob reads as a pattern
            matches = [pattern]
        paths.extend(Path(m) for m in matches)
    if not paths:
        raise CliError("no JUnit XML files matched")
    messages: list[str] = []
    hist = load_histories(paths, messages)
    for message in messages:
        print(f"warning: {message}", file=sys.stderr)
    skipped = sum(1 for m in messages if m.startswith("skipped "))
    if skipped and skipped == len({p.resolve() for p in paths}):
        raise CliError("none of the JUnit XML files could be read")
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
        return EXIT_OK
    print(flake_json(rows) if args.json else to_table(rows))
    return EXIT_OK


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _add_change_options(p: argparse.ArgumentParser) -> None:
    """Options that describe the change and how to map it (select and run)."""
    p.add_argument("--root", default=".", help="project root (default: .)")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--base", help="git ref to diff the working tree against (default: HEAD)")
    source.add_argument("--diff-file", help="read a git-style unified diff instead of running git")
    source.add_argument("--files", nargs="*", help="explicit list of changed files")
    p.add_argument("--explain", action="store_true", help="show why each test was selected")
    p.add_argument("--ignore-noncode", action="store_true",
                   help="do not widen to a full run for unmapped data/config changes "
                        "(can skip affected tests)")
    p.add_argument("--llm-narrow", action="store_true",
                   help="let an LLM map otherwise-unmapped changes to tests instead of "
                        "running everything (heuristic; needs IMPACTEST_LLM_API_KEY)")


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(
        prog="impactest",
        description="Impact-based test selection and flaky-test detection for Python CI.",
        epilog=EXIT_CODES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("select", help="select tests impacted by a change",
                       epilog=EXIT_CODES, formatter_class=argparse.RawDescriptionHelpFormatter)
    _add_change_options(s)
    s.add_argument("--format", choices=["list", "pytest", "json"], default="list")
    s.set_defaults(func=_cmd_select)

    r = sub.add_parser(
        "run", help="run pytest on the tests impacted by a change",
        usage="impactest run [options] [-- pytest arguments]",
        description="Run pytest on the tests impacted by a change: only those files, the "
                    "full suite when the change cannot be mapped, or nothing when no test "
                    "is impacted. pytest runs from --root. When no change is found at all, "
                    "the full suite runs, so a wrong --base never passes without testing.",
        epilog=EXIT_CODES, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _add_change_options(r)
    r.set_defaults(func=_cmd_run)

    f = sub.add_parser("flake", help="score test flakiness from JUnit XML history",
                       epilog=EXIT_CODES, formatter_class=argparse.RawDescriptionHelpFormatter)
    f.add_argument("xml", nargs="+",
                   help="JUnit XML files or glob patterns, one file per run; runs are "
                        "ordered by the report timestamp, then file modification time")
    f.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    f.add_argument("--min-runs", type=_positive_int, default=2,
                   help="minimum runs before classifying (default: 2)")
    f.add_argument("--quarantine", action="store_true",
                   help="print pytest node ids of flaky tests, one per line, for use "
                        "with 'pytest --deselect'; tests whose latest run failed are "
                        "never listed")
    f.set_defaults(func=_cmd_flake)

    argv = list(sys.argv[1:] if argv is None else argv)
    pytest_args: list[str] = []
    if argv[:1] == ["run"] and "--" in argv:  # everything after -- goes to pytest
        cut = argv.index("--")
        argv, pytest_args = argv[:cut], argv[cut + 1:]
    args = parser.parse_args(argv)
    args.pytest_args = pytest_args
    try:
        return args.func(args)
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
