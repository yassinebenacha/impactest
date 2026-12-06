import json

from impactest.cli import main


def make_project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "core.py").write_text("def f():\n    return 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("from pkg import core\n")
    return tmp_path


def test_cli_select_list(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path)), "--files", "pkg/core.py"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "tests/test_core.py" in out
    assert "RUN ALL" not in out


def test_cli_select_pytest_format_run_all_prints_nothing(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path)), "--files", "conftest.py", "--format", "pytest"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.strip() == ""


def test_cli_select_json(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path)), "--files", "pkg/core.py", "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["run_all"] is False
    assert "tests/test_core.py" in data["tests"]


def test_cli_flake(tmp_path, capsys):
    (tmp_path / "r1.xml").write_text(
        '<testsuite><testcase classname="t" name="a"/></testsuite>')
    (tmp_path / "r2.xml").write_text(
        '<testsuite><testcase classname="t" name="a"><failure>x</failure></testcase></testsuite>')
    rc = main(["flake", str(tmp_path / "*.xml")])
    out = capsys.readouterr().out
    assert rc == 0
    assert "flaky" in out
