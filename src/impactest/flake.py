"""Flaky-test detection from a history of JUnit XML reports.

Each report is one run. In each run a test is "pass", "fail", or "flaky" when
the report records both outcomes for it: a retry that disagreed on the same
code, the strongest evidence of flakiness.

Classification, from the runs where the test was not skipped, oldest first:

- insufficient-data: fewer runs than --min-runs.
- always-failing: every run failed.
- failing: it failed in the latest two runs or more, or failed in the latest
  run with no earlier sign of flakiness. This is a regression (or a test that
  just started failing), never a quarantine candidate.
- flaky: a retry disagreed, or a failure recovered (passed before and after).
- stable: everything else: always passed, or failed at the start of the
  history and has passed since.

flake_score is the share of runs with evidence of flakiness (retries that
disagreed plus failing runs that recovered), from 0 to 1.

Without the commit each run tested, a failure that recovered may also be a
regression fixed by a later commit; `recoveries` and `retry_flips` show the
evidence behind each label.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

# Child elements that record failed attempts before a rerun (Maven Surefire
# and compatible reporters).
RETRY_TAGS = ("flakyFailure", "flakyError", "rerunFailure", "rerunError")

_ORDER = {"flaky": 0, "failing": 1, "always-failing": 2, "insufficient-data": 3, "stable": 4}


@dataclass
class TestHistory:
    key: str
    results: list[str] = field(default_factory=list)  # 'pass' | 'fail' | 'flaky', in run order


def _case_key(tc: "ET.Element") -> str:
    cls = tc.get("classname") or ""
    name = tc.get("name") or ""
    return f"{cls}::{name}" if cls else name


def _outcomes(tc: "ET.Element") -> list[str]:
    """Outcomes of one <testcase>, counting retries recorded inside it."""
    failed = tc.find("failure") is not None or tc.find("error") is not None
    final = "fail" if failed else "pass"
    retried = any(tc.find(tag) is not None for tag in RETRY_TAGS)
    return ["fail", final] if retried else [final]


def _read_report(path: Path) -> "tuple[str, dict[str, list[str]]]":
    """(timestamp, test key -> outcomes in document order) for one report."""
    tree = ET.parse(path)
    stamp = next((s.get("timestamp") for s in tree.iter("testsuite") if s.get("timestamp")), "")
    out: dict[str, list[str]] = {}
    for tc in tree.iter("testcase"):
        if tc.find("skipped") is not None:
            continue
        out.setdefault(_case_key(tc), []).extend(_outcomes(tc))
    return stamp or "", out


def parse_junit(path: Path) -> dict[str, list[str]]:
    """Map test key to its status(es) in document order.

    Retry plugins emit one <testcase> per attempt, so a key can appear several
    times in one report; every observation is preserved.
    """
    return _read_report(path)[1]


def load_histories(paths: "list[Path]", messages: "list[str] | None" = None) -> dict[str, TestHistory]:
    """Per-test results across reports, oldest run first.

    Each file is one run, ordered by its JUnit `timestamp`, then modification
    time, then name; the same file given twice counts once. A file that cannot
    be read raises, unless `messages` is given: then it is skipped and
    described there, along with a note when some reports have no timestamp.
    """
    given = {Path(p).resolve(): Path(p) for p in reversed(list(paths))}
    reports = []
    for resolved in dict.fromkeys(Path(p).resolve() for p in paths):
        try:
            stamp, cases = _read_report(resolved)
            mtime = resolved.stat().st_mtime
        except (ET.ParseError, OSError) as exc:
            if messages is None:
                raise
            messages.append(f"skipped {given[resolved]}: {exc}")
            continue
        reports.append((stamp, mtime, resolved.name, cases))
    untimed = sum(1 for r in reports if not r[0])
    if messages is not None and untimed:
        messages.append(
            f"{untimed} of {len(reports)} report(s) have no timestamp; they are ordered "
            "by file modification time, which may not be the order the runs happened"
        )
    reports.sort(key=lambda r: r[:3])
    hist: dict[str, TestHistory] = {}
    for _stamp, _mtime, _name, cases in reports:
        for key, statuses in cases.items():
            # Both outcomes inside one report: a retry disagreed.
            obs = "flaky" if len(set(statuses)) > 1 else statuses[0]
            hist.setdefault(key, TestHistory(key=key)).results.append(obs)
    return hist


def _evidence(results: list[str]) -> "tuple[int, int, int, int]":
    """(retry flips, recovered failure streaks, runs in them, current failing streak)."""
    retry_flips = results.count("flaky")
    recoveries = recovered_runs = 0
    i, n = 0, len(results)
    while i < n:
        if results[i] != "fail":
            i += 1
            continue
        j = i
        while j < n and results[j] == "fail":
            j += 1
        if i > 0 and j < n:  # passed before and after: the failure recovered
            recoveries += 1
            recovered_runs += j - i
        i = j
    streak = 0
    for value in reversed(results):
        if value != "fail":
            break
        streak += 1
    return retry_flips, recoveries, recovered_runs, streak


def score(hist: dict[str, TestHistory], min_runs: int = 2) -> list[dict]:
    rows = []
    for h in hist.values():
        r = h.results
        n = len(r)
        retry_flips, recoveries, recovered_runs, streak = _evidence(r)
        evidence = retry_flips + recovered_runs
        if n < min_runs:
            label = "insufficient-data"
        elif all(v == "fail" for v in r):
            label = "always-failing"
        elif streak >= 2 or (streak == 1 and evidence == 0):
            label = "failing"
        elif evidence:
            label = "flaky"
        else:
            label = "stable"
        rows.append({
            "test": h.key,
            "classification": label,
            "runs": n,
            "failures": r.count("fail") + r.count("flaky"),
            "transitions": sum(1 for a, b in zip(r, r[1:]) if a != b) + r.count("flaky"),
            "retry_flips": retry_flips,
            "recoveries": recoveries,
            "failing_streak": streak,
            "last": r[-1] if r else None,
            "flake_score": round(evidence / n, 3) if n else 0.0,
        })
    return sorted(rows, key=lambda x: (_ORDER[x["classification"]], -x["flake_score"],
                                       -x["failures"], x["test"]))


def quarantine(rows: list[dict]) -> "tuple[list[str], list[str]]":
    """(node ids to deselect, flaky tests held back because their latest run failed)."""
    flaky = [r for r in rows if r["classification"] == "flaky"]
    keep = [to_node_id(r["test"]) for r in flaky if r["last"] != "fail"]
    held = [to_node_id(r["test"]) for r in flaky if r["last"] == "fail"]
    return keep, held


def to_node_id(test_key: str) -> str:
    """Best-effort JUnit 'classname::name' -> pytest node id.

    Class-based keys (tests.test_api.TestFoo::test_bar) become
    tests/test_api.py::TestFoo::test_bar, nested classes included
    (tests.test_api.TestA.TestB::test_x -> tests/test_api.py::TestA::TestB::test_x);
    plain function keys become tests/test_api.py::test_bar. Class segments
    are detected by an uppercase first letter, matching pytest's naming
    convention.
    """
    if "::" not in test_key:
        return test_key
    classname, name = test_key.rsplit("::", 1)
    parts = classname.split(".")
    for i, part in enumerate(parts):
        if part[:1].isupper():
            if i == 0:
                return test_key  # no module to turn into a path
            return "::".join(["/".join(parts[:i]) + ".py", *parts[i:], name])
    return "/".join(parts) + ".py::" + name


def to_json(rows: list[dict]) -> str:
    return json.dumps(rows, indent=2)


def to_table(rows: list[dict]) -> str:
    lines = [f"{'classification':<18} {'flake':>5} {'fail/runs':>9}  {'last':<5}  test"]
    for r in rows:
        lines.append(
            f"{r['classification']:<18} {r['flake_score']:>5.2f} "
            f"{r['failures']:>4}/{r['runs']:<4}  {r['last'] or '-':<5}  {r['test']}"
        )
    return "\n".join(lines)
