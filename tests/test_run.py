import subprocess
import sys

import pytest

import impactest.cli as cli
from impactest.cli import main


def make_project(make_tree):
    return make_tree({
        "pytest.ini": "[pytest]\npythonpath = .\ntestpaths = tests\n",
        "pkg/__init__.py": "",
        "pkg/core.py": "def f():\n    return 1\n",
        "pkg/other.py": "def g():\n    return 1\n",
        "tests/test_core.py": "from pkg.core import f\n\ndef test_f():\n    assert f() == 1\n",
        "tests/test_other.py": "from pkg.other import g\n\ndef test_g():\n    assert g() == 1\n",
    })


class Calls(list):
    """Recorded (command, cwd) pairs; `code` is what the fake pytest returns."""
    code = 0


@pytest.fixture
def calls(monkeypatch):
    """Record pytest invocations instead of running them."""
    recorded = Calls()

    def fake_call(command, cwd):
        recorded.append((command, cwd))
        return recorded.code

    monkeypatch.setattr(cli.subprocess, "call", fake_call)
    return recorded


PYTEST = [sys.executable, "-m", "pytest"]


def test_runs_only_the_impacted_files_with_extra_pytest_args(make_tree, calls, capsys):
    root = make_project(make_tree)
    rc = main(["run", "--root", str(root), "--files", "pkg/core.py", "--", "-x", "-q"])
    assert rc == 0
    assert calls == [(PYTEST + ["tests/test_core.py", "-x", "-q"], root.resolve())]
    err = capsys.readouterr().err
    assert "running 1 test file(s) impacted by the change" in err


def test_full_run_passes_no_paths(make_tree, calls, capsys):
    root = make_project(make_tree)
    rc = main(["run", "--root", str(root), "--files", "data/rates.json"])
    assert rc == 0
    assert calls == [(PYTEST, root.resolve())]
    assert "running the full test suite" in capsys.readouterr().err


def test_nothing_impacted_runs_nothing(make_tree, calls, capsys):
    root = make_project(make_tree)
    rc = main(["run", "--root", str(root), "--files", "README.md"])
    assert rc == 0
    assert calls == []
    assert "nothing to run" in capsys.readouterr().err


def test_no_changes_at_all_runs_the_full_suite(make_tree, calls, capsys):
    root = make_project(make_tree)
    rc = main(["run", "--root", str(root), "--files"])
    assert rc == 0
    assert calls == [(PYTEST, root.resolve())]
    assert "no changed files detected; running the full test suite" in capsys.readouterr().err


def test_pytest_exit_code_is_returned(make_tree, calls):
    calls.code = 1
    root = make_project(make_tree)
    assert main(["run", "--root", str(root), "--files", "pkg/core.py"]) == 1


def test_impactest_errors_still_exit_2(make_tree, calls, capsys):
    root = make_project(make_tree)
    rc = main(["run", "--root", str(root), "--diff-file", str(root / "missing.diff")])
    assert rc == 2
    assert calls == []


def test_tests_outside_testpaths_are_left_out(make_tree, calls, capsys):
    root = make_project(make_tree)
    (root / "examples" / "tests").mkdir(parents=True)
    (root / "examples" / "tests" / "test_demo.py").write_text("from pkg.core import f\n")
    rc = main(["run", "--root", str(root), "--files", "pkg/core.py"])
    assert rc == 0
    assert calls == [(PYTEST + ["tests/test_core.py"], root.resolve())]
    assert "left out 1 impacted test file(s) outside testpaths" in capsys.readouterr().err


def test_run_really_runs_pytest_and_catches_the_bug(make_tree):
    # No stub: impactest run starts pytest for real on the selected file.
    root = make_project(make_tree)
    (root / "pkg" / "core.py").write_text("def f():\n    return 2  # bug\n")
    result = subprocess.run(
        [sys.executable, "-m", "impactest.cli", "run", "--root", str(root),
         "--files", "pkg/core.py", "--", "-p", "no:cacheprovider"],
        capture_output=True, text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(cli.Path(cli.__file__).parents[1])},
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed" in result.stdout
    assert "test_other" not in result.stdout
