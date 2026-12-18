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


def write_reports(tmp_path, statuses, name="tests.test_a::test_x"):
    cls, test = name.split("::")
    for i, status in enumerate(statuses):
        body = "<failure>x</failure>" if status == "fail" else ""
        (tmp_path / f"r{i}.xml").write_text(
            f'<testsuite timestamp="2026-01-0{i + 1}T00:00:00">'
            f'<testcase classname="{cls}" name="{test}">{body}</testcase></testsuite>')


def test_cli_flake(tmp_path, capsys):
    write_reports(tmp_path, ["pass", "fail", "pass"])
    rc = main(["flake", str(tmp_path / "*.xml")])
    out = capsys.readouterr().out
    assert rc == 0
    assert "flaky" in out


def test_cli_flake_quarantine_keeps_stdout_clean(tmp_path, capsys):
    write_reports(tmp_path, ["pass", "fail", "pass"])
    rc = main(["flake", str(tmp_path / "*.xml"), "--quarantine"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == "tests/test_a.py::test_x\n"


def test_cli_flake_quarantine_skips_regressions(tmp_path, capsys):
    write_reports(tmp_path, ["pass"] * 5 + ["fail"] * 3)
    rc = main(["flake", str(tmp_path / "*.xml"), "--quarantine"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out == ""  # nothing a --deselect pipe could pick up
    assert "no flaky tests to quarantine" in captured.err


def test_cli_flake_skips_broken_reports(tmp_path, capsys):
    write_reports(tmp_path, ["pass", "fail", "pass"])
    (tmp_path / "r9.xml").write_text("<testsuite><testcase")
    rc = main(["flake", str(tmp_path / "*.xml")])
    captured = capsys.readouterr()
    assert rc == 0
    assert "warning: skipped" in captured.err
    assert "flaky" in captured.out


def test_cli_flake_fails_when_no_report_is_readable(tmp_path, capsys):
    (tmp_path / "r1.xml").write_text("<testsuite><testcase")
    rc = main(["flake", str(tmp_path / "*.xml")])
    assert rc == 2
    assert "none of the JUnit XML files could be read" in capsys.readouterr().err


def test_to_node_id():
    from impactest.cli import to_node_id
    assert to_node_id("tests.test_core::test_f") == "tests/test_core.py::test_f"
    assert to_node_id("plainname") == "plainname"
    # class-based JUnit keys: the class belongs after the module path
    assert to_node_id("tests.test_api.TestFoo::test_bar") == "tests/test_api.py::TestFoo::test_bar"
    assert to_node_id("tests.test_api.TestFoo::test_bar[param]") == "tests/test_api.py::TestFoo::test_bar[param]"
    # nested classes are separate node id segments
    assert to_node_id("tests.test_api.TestA.TestB::test_x") == "tests/test_api.py::TestA::TestB::test_x"
    assert to_node_id("TestNoModule::test_x") == "TestNoModule::test_x"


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


def test_llm_failure_keeps_the_fallback(tmp_path, capsys, monkeypatch):
    import impactest.llm as llm
    proj = make_project(tmp_path)
    (proj / "data.json").write_text("{}")

    def too_many(unmapped, tests):
        raise RuntimeError("too many files to send whole")

    monkeypatch.setattr(llm, "suggest_tests", too_many)
    rc = main(["select", "--root", str(proj), "--files", "data.json", "--llm-narrow", "--format", "json"])
    captured = capsys.readouterr()
    data = json.loads(captured.out)
    assert rc == 0
    assert data["run_all"] is True
    assert data["llm_narrowed"] is False
    assert "LLM narrow failed, keeping the full-run fallback: too many files" in captured.err


# --- errors and exit codes ---------------------------------------------------

def assert_clean_error(rc, captured, text):
    assert rc == 2
    assert f"error: {text}" in captured.err or text in captured.err
    assert "Traceback" not in captured.err


def test_missing_diff_file_is_a_clean_error(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path)), "--diff-file", str(tmp_path / "nope.diff")])
    assert_clean_error(rc, capsys.readouterr(), "cannot read diff file")


def test_diff_file_without_git_headers_is_an_error(tmp_path, capsys):
    diff = tmp_path / "plain.diff"
    diff.write_text("--- a.py\n+++ a.py\n@@ -1 +1 @@\n-x\n+y\n")
    rc = main(["select", "--root", str(make_project(tmp_path)), "--diff-file", str(diff)])
    assert_clean_error(rc, capsys.readouterr(), "has no 'diff --git' sections")


def test_empty_diff_file_means_no_changes(tmp_path, capsys):
    diff = tmp_path / "empty.diff"
    diff.write_text("")
    rc = main(["select", "--root", str(make_project(tmp_path)), "--diff-file", str(diff)])
    assert rc == 1
    assert "no changed files detected" in capsys.readouterr().err


def test_empty_files_list_means_no_changes(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path)), "--files"])
    assert rc == 1


def test_outside_a_git_repository_shows_gits_message(tmp_path, capsys):
    rc = main(["select", "--root", str(make_project(tmp_path))])
    assert_clean_error(rc, capsys.readouterr(), "not a git repository")


def test_root_must_be_a_directory(tmp_path, capsys):
    rc = main(["select", "--root", str(tmp_path / "missing"), "--files", "a.py"])
    assert_clean_error(rc, capsys.readouterr(), "is not a directory")


def test_change_sources_are_mutually_exclusive(tmp_path, capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["select", "--root", str(tmp_path), "--files", "a.py", "--base", "HEAD"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_min_runs_must_be_positive(tmp_path, capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["flake", str(tmp_path / "*.xml"), "--min-runs", "0"])
    assert exc.value.code == 2


def test_flake_without_matches_is_a_clean_error(tmp_path, capsys):
    rc = main(["flake", str(tmp_path / "*.xml")])
    assert_clean_error(rc, capsys.readouterr(), "no JUnit XML files matched")


def test_help_documents_exit_codes(capsys):
    import pytest
    with pytest.raises(SystemExit):
        main(["select", "--help"])
    out = capsys.readouterr().out
    assert "exit codes:" in out and "no changed files were found" in out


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
