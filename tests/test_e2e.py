"""End to end: introduce a real bug and check the selected tests catch it."""
import subprocess
import sys

from impactest.select import select_tests


def run_pytest(root, paths):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *paths],
        cwd=root, capture_output=True, text=True,
    )


def test_bug_reached_only_through_a_fixture_is_caught(make_tree):
    # The audit's false green: test_users gets pkg.db through a conftest
    # fixture and never imports it, so only test_db used to be selected.
    root = make_tree({
        "pytest.ini": "[pytest]\npythonpath = .\n",
        "pkg/__init__.py": "",
        "pkg/db.py": "def connect():\n    return 2  # bug: was 1\n\ndef name():\n    return 'db'\n",
        "tests/conftest.py": (
            "import pytest\nfrom pkg.db import connect\n\n"
            "@pytest.fixture\ndef db():\n    return connect()\n"
        ),
        "tests/test_users.py": "def test_users(db):\n    assert db == 1\n",
        "tests/test_db.py": "from pkg.db import name\n\ndef test_name():\n    assert name() == 'db'\n",
    })
    sel = select_tests(root, ["pkg/db.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_db.py", "tests/test_users.py"]
    result = run_pytest(root, sel.test_paths)
    assert result.returncode == 1, result.stdout
    assert "1 failed, 1 passed" in result.stdout
