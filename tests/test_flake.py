import json

from impactest.flake import load_histories, parse_junit, score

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
    assert rows["t::b"]["flake_score"] == 1.0


def test_min_runs(tmp_path):
    p = tmp_path / "one.xml"
    p.write_text(RUN1)
    rows = score(load_histories([p]), min_runs=2)
    assert all(r["classification"] == "insufficient-data" for r in rows)


def test_timestamp_ordering_beats_mtime(tmp_path):
    older = tmp_path / "b_later_mtime.xml"
    older.write_text('<testsuite timestamp="2026-01-01T10:00:00"><testcase classname="t" name="z"><failure>x</failure></testcase></testsuite>')
    newer = tmp_path / "a_earlier_mtime.xml"
    newer.write_text('<testsuite timestamp="2026-01-02T10:00:00"><testcase classname="t" name="z"/></testsuite>')
    import os
    os.utime(older, (1000000000, 1000000000))
    hist = load_histories([newer, older])
    assert hist["t::z"].results == ["fail", "pass"]
