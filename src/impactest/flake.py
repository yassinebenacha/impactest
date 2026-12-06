"""Flaky-test detection from a history of JUnit XML reports."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TestHistory:
    key: str
    results: list[str] = field(default_factory=list)  # 'pass' | 'fail', in run order


def _case_key(tc: "ET.Element") -> str:
    cls = tc.get("classname") or ""
    name = tc.get("name") or ""
    return f"{cls}::{name}" if cls else name


def parse_junit(path: Path) -> dict[str, list[str]]:
    """Map test key to its status(es) in document order.

    Retry plugins emit one <testcase> per attempt, so a key can appear several
    times in one report; every observation is preserved.
    """
    tree = ET.parse(path)
    out: dict[str, list[str]] = {}
    for tc in tree.iter("testcase"):
        if tc.find("skipped") is not None:
            continue
        status = "fail" if (tc.find("failure") is not None or tc.find("error") is not None) else "pass"
        out.setdefault(_case_key(tc), []).append(status)
    return out


def _report_timestamp(path: Path) -> str:
    try:
        for ts in ET.parse(path).iter("testsuite"):
            stamp = ts.get("timestamp")
            if stamp:
                return stamp
    except ET.ParseError:
        pass
    return ""


def load_histories(paths: list[Path]) -> dict[str, TestHistory]:
    paths = sorted(paths, key=lambda p: (_report_timestamp(p), p.stat().st_mtime, p.name))
    hist: dict[str, TestHistory] = {}
    for p in paths:
        for key, statuses in parse_junit(p).items():
            # fail-then-pass (or the reverse) inside one report is a retry and
            # already a flake signal on its own.
            obs = "flaky" if len(set(statuses)) > 1 else statuses[0]
            hist.setdefault(key, TestHistory(key=key)).results.append(obs)
    return hist


def score(hist: dict[str, TestHistory], min_runs: int = 2) -> list[dict]:
    rows = []
    for h in hist.values():
        r = h.results
        n = len(r)
        fails = r.count("fail") + r.count("flaky")
        transitions = sum(1 for a, b in zip(r, r[1:]) if a != b) + r.count("flaky")
        if n < min_runs:
            label = "insufficient-data"
        elif all(v == "fail" for v in r):
            label = "always-failing"
        elif transitions == 0:
            label = "stable"
        else:
            label = "flaky"
        rows.append({
            "test": h.key,
            "runs": n,
            "failures": fails,
            "transitions": transitions,
            "flake_score": round(transitions / max(n - 1, 1), 3),
            "classification": label,
        })
    return sorted(rows, key=lambda x: (-x["transitions"], -x["failures"], x["test"]))


def to_json(rows: list[dict]) -> str:
    return json.dumps(rows, indent=2)


def to_table(rows: list[dict]) -> str:
    lines = [f"{'classification':<18} {'flake':>5} {'fail/runs':>9}  test"]
    for r in rows:
        lines.append(
            f"{r['classification']:<18} {r['flake_score']:>5.2f} "
            f"{r['failures']:>4}/{r['runs']:<4}  {r['test']}"
        )
    return "\n".join(lines)
