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


def test_cli_files_accepts_absolute_paths(tmp_path, capsys):
    root = make_project(tmp_path)
    rc = main(["select", "--root", str(root), "--files", str(root / "pkg" / "core.py")])
    assert rc == 0
    assert "tests/test_core.py" in capsys.readouterr().out


def test_cli_subfolder_root_selects_with_git(tmp_path, capsys):
    import subprocess
    api = tmp_path / "services" / "api"
    api.mkdir(parents=True)
    make_project(api)
    (tmp_path / "README.md").write_text("x\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
        subprocess.run(["git", "-c", "user.email=t@t.t", "-c", "user.name=t", *args],
                       cwd=tmp_path, check=True, capture_output=True)
    (api / "pkg" / "core.py").write_text("def f():\n    return 2\n")
    (tmp_path / "README.md").write_text("y\n")  # a doc outside the root: ignored
    rc = main(["select", "--root", str(api), "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["run_all"] is False
    assert list(data["tests"]) == ["tests/test_core.py"]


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


def test_to_node_id():
    from impactest.cli import to_node_id
    assert to_node_id("tests.test_core::test_f") == "tests/test_core.py::test_f"
    assert to_node_id("plainname") == "plainname"
    # class-based JUnit keys: the class belongs after the module path
    assert to_node_id("tests.test_api.TestFoo::test_bar") == "tests/test_api.py::TestFoo::test_bar"
    assert to_node_id("tests.test_api.TestFoo::test_bar[param]") == "tests/test_api.py::TestFoo::test_bar[param]"


def test_cli_git_path_uses_statuses(tmp_path, capsys):
    import subprocess
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "core.py").write_text("def f():\n    return 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("from pkg import core\n")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t.t", "-c", "user.name=t", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t.t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=tmp_path, check=True)
    (tmp_path / "pkg" / "core.py").unlink()
    rc = main(["select", "--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "file deleted" in out


def test_llm_narrow_keeps_fallback_when_model_suggests_nothing(tmp_path, capsys, monkeypatch):
    import impactest.llm as llm
    proj = make_project(tmp_path)
    (proj / "data.json").write_text("{}")
    monkeypatch.setattr(llm, "suggest_tests", lambda unmapped, tests: [])
    rc = main(["select", "--root", str(proj), "--files", "data.json", "--llm-narrow", "--format", "json"])
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert rc == 0
    assert data["run_all"] is True          # safe fallback kept
    assert data["tests"] == {}
    assert data["llm_narrowed"] is False
    assert "suggested no tests" in captured.err


def test_llm_narrow_disables_fallback_only_with_suggestions(tmp_path, capsys, monkeypatch):
    import impactest.llm as llm
    proj = make_project(tmp_path)
    (proj / "data.json").write_text("{}")
    monkeypatch.setattr(llm, "suggest_tests", lambda unmapped, tests: ["tests/test_core.py"])
    rc = main(["select", "--root", str(proj), "--files", "data.json", "--llm-narrow", "--format", "json"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["run_all"] is False
    assert data["llm_narrowed"] is True
    assert "tests/test_core.py" in data["tests"]


def test_option_like_base_is_rejected(tmp_path, capsys):
    proj = make_project(tmp_path)
    import subprocess
    subprocess.run(["git", "init", "-q"], cwd=proj, check=True)
    target = tmp_path / "injected.txt"
    rc = main(["select", "--root", str(proj), f"--base=--output={target}"])
    err = capsys.readouterr().err
    assert rc == 2
    assert "invalid git ref" in err
    assert not target.exists()   # git never ran with the injected option
