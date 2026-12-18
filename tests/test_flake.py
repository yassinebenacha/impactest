import xml.etree.ElementTree as ET

import pytest

from impactest.flake import load_histories, parse_junit, quarantine, score

RUN1 = """<testsuite><testcase classname="t" name="a"/><testcase classname="t" name="b"/>
<testcase classname="t" name="c"><failure>boom</failure></testcase></testsuite>"""
RUN2 = """<testsuite><testcase classname="t" name="a"/><testcase classname="t" name="b">
<failure>boom</failure></testcase><testcase classname="t" name="c">
<failure>boom</failure></testcase></testsuite>"""
RUN3 = """<testsuite><testcase classname="t" name="a"/><testcase classname="t" name="b"/>
<testcase classname="t" name="c"><failure>boom</failure></testcase></testsuite>"""


def write_runs(tmp_path):
    paths = []
    for i, content in enumerate([RUN1, RUN2, RUN3], start=1):
        p = tmp_path / f"run{i}.xml"
        p.write_text(content)
        paths.append(p)
    return paths


def test_parse_junit(tmp_path):
    p = tmp_path / "r.xml"
    p.write_text(RUN2)
    assert parse_junit(p) == {"t::a": ["pass"], "t::b": ["fail"], "t::c": ["fail"]}


def test_retry_within_one_report_counts_as_flaky(tmp_path):
    p = tmp_path / "retry.xml"
    p.write_text("""<testsuite>
<testcase classname="t" name="r"><failure>boom</failure></testcase>
<testcase classname="t" name="r"/>
</testsuite>""")
    p2 = tmp_path / "clean.xml"
    p2.write_text('<testsuite><testcase classname="t" name="r"/></testsuite>')
    rows = {r["test"]: r for r in score(load_histories([p, p2]))}
    assert rows["t::r"]["classification"] == "flaky"


def test_score_classifications(tmp_path):
    hist = load_histories(write_runs(tmp_path))
    rows = {r["test"]: r for r in score(hist)}
    assert rows["t::a"]["classification"] == "stable"
    assert rows["t::b"]["classification"] == "flaky"
    assert rows["t::b"]["transitions"] == 2
    assert rows["t::c"]["classification"] == "always-failing"
    # pass, fail, pass: one of three runs shows flakiness
    assert rows["t::b"]["flake_score"] == 0.333
    assert rows["t::b"]["recoveries"] == 1


def test_min_runs(tmp_path):
    p = tmp_path / "one.xml"
    p.write_text(RUN1)
    rows = score(load_histories([p]), min_runs=2)
    assert all(r["classification"] == "insufficient-data" for r in rows)


def history(tmp_path, statuses, cls="t", name="x"):
    """One report per run with increasing timestamps; returns the paths."""
    paths = []
    for i, status in enumerate(statuses):
        body = {"fail": "<failure>boom</failure>",
                "flaky": "<flakyFailure>boom</flakyFailure>"}.get(status, "")
        p = tmp_path / f"run{i:02d}.xml"
        p.write_text(f'<testsuite timestamp="2026-01-{i + 1:02d}T10:00:00">'
                     f'<testcase classname="{cls}" name="{name}">{body}</testcase></testsuite>')
        paths.append(p)
    return paths


def classify(tmp_path, statuses):
    (row,) = score(load_histories(history(tmp_path, statuses)))
    return row


def test_regression_that_is_still_failing_is_not_flaky(tmp_path):
    row = classify(tmp_path, ["pass"] * 5 + ["fail"] * 5)
    assert row["classification"] == "failing"
    assert row["flake_score"] == 0.0
    assert row["failing_streak"] == 5


def test_fixed_test_is_stable(tmp_path):
    row = classify(tmp_path, ["fail"] * 3 + ["pass"] * 7)
    assert row["classification"] == "stable"
    assert row["flake_score"] == 0.0


def test_isolated_failure_among_passes_is_flaky(tmp_path):
    row = classify(tmp_path, ["pass"] * 4 + ["fail"] + ["pass"] * 5)
    assert row["classification"] == "flaky"
    assert row["flake_score"] == 0.1
    assert row["recoveries"] == 1


def test_single_latest_failure_without_history_is_failing(tmp_path):
    assert classify(tmp_path, ["pass", "fail"])["classification"] == "failing"


def test_latest_failure_of_a_known_flaky_test_stays_flaky(tmp_path):
    row = classify(tmp_path, ["pass", "fail", "pass", "pass", "fail"])
    assert row["classification"] == "flaky"
    assert row["last"] == "fail"


def test_two_failures_in_a_row_at_the_end_is_failing_even_if_flaky(tmp_path):
    row = classify(tmp_path, ["pass", "fail", "pass", "fail", "fail"])
    assert row["classification"] == "failing"


def test_scores_stay_between_0_and_1(tmp_path):
    # A retry that disagreed, then a pass: the old formula scored this 2.0.
    p = tmp_path / "r1.xml"
    p.write_text('<testsuite timestamp="2026-01-01"><testcase classname="t" name="x">'
                 '<failure/></testcase><testcase classname="t" name="x"/></testsuite>')
    p2 = tmp_path / "r2.xml"
    p2.write_text('<testsuite timestamp="2026-01-02"><testcase classname="t" name="x"/></testsuite>')
    (row,) = score(load_histories([p, p2]))
    assert row["classification"] == "flaky"
    assert row["flake_score"] == 0.5
    assert row["retry_flips"] == 1


def test_retry_elements_inside_a_testcase_count_as_a_retry_flip(tmp_path):
    row = classify(tmp_path, ["pass", "flaky", "pass"])
    assert row["classification"] == "flaky"
    assert row["retry_flips"] == 1
    # rerunFailure plus a final failure: every attempt failed, not a flip
    p = tmp_path / "all_failed.xml"
    p.write_text('<testsuite><testcase classname="t" name="y"><rerunFailure/><failure/>'
                 '</testcase></testsuite>')
    assert parse_junit(p) == {"t::y": ["fail", "fail"]}


def test_same_report_given_twice_counts_once(tmp_path):
    paths = history(tmp_path, ["pass", "fail", "pass"])
    (row,) = score(load_histories(paths + [paths[0]]))
    assert row["runs"] == 3


def test_unreadable_report_is_skipped_with_a_message(tmp_path):
    paths = history(tmp_path, ["pass", "fail", "pass"])
    broken = tmp_path / "truncated.xml"
    broken.write_text('<testsuite><testcase classname="t" name="x"')
    messages = []
    hist = load_histories(paths + [broken], messages)
    assert hist["t::x"].results == ["pass", "fail", "pass"]
    assert any(m.startswith(f"skipped {broken}") for m in messages)
    with pytest.raises(ET.ParseError):
        load_histories(paths + [broken])


def test_missing_timestamps_are_reported(tmp_path):
    (tmp_path / "a.xml").write_text('<testsuite><testcase classname="t" name="x"/></testsuite>')
    messages = []
    load_histories([tmp_path / "a.xml"], messages)
    assert messages == ["1 of 1 report(s) have no timestamp; they are ordered by file "
                        "modification time, which may not be the order the runs happened"]


def test_quarantine_never_lists_a_test_whose_latest_run_failed():
    rows = [
        {"test": "tests.test_a::test_flaky", "classification": "flaky", "last": "pass"},
        {"test": "tests.test_a::test_flaky_now_red", "classification": "flaky", "last": "fail"},
        {"test": "tests.test_a::test_broken", "classification": "failing", "last": "fail"},
    ]
    keep, held = quarantine(rows)
    assert keep == ["tests/test_a.py::test_flaky"]
    assert held == ["tests/test_a.py::test_flaky_now_red"]


def test_timestamp_ordering_beats_mtime(tmp_path):
    older = tmp_path / "b_later_mtime.xml"
    older.write_text('<testsuite timestamp="2026-01-01T10:00:00"><testcase classname="t" name="z"><failure>x</failure></testcase></testsuite>')
    newer = tmp_path / "a_earlier_mtime.xml"
    newer.write_text('<testsuite timestamp="2026-01-02T10:00:00"><testcase classname="t" name="z"/></testsuite>')
    import os
    os.utime(older, (1000000000, 1000000000))
    hist = load_histories([newer, older])
    assert hist["t::z"].results == ["fail", "pass"]
