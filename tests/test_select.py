from impactest.select import list_test_files, select_tests


def make_project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "core.py").write_text("def f():\n    return 1\n")
    (tmp_path / "pkg" / "api.py").write_text("from pkg import core\n")
    (tmp_path / "pkg" / "unused.py").write_text("def g():\n    return 2\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("from pkg import core\n")
    (tmp_path / "tests" / "test_api.py").write_text("from pkg import api\n")
    (tmp_path / "tests" / "test_unrelated.py").write_text("def test_ok():\n    assert True\n")
    return tmp_path


def test_changed_core_selects_dependents(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/core.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_api.py", "tests/test_core.py"]


def test_changed_test_selects_itself(tmp_path):
    sel = select_tests(make_project(tmp_path), ["tests/test_core.py"])
    assert sel.test_paths == ["tests/test_core.py"]
    assert not sel.run_all


def test_leaf_change_selects_nothing_extra(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/unused.py"])
    assert not sel.run_all
    assert sel.test_paths == []


def test_conftest_triggers_full_run(tmp_path):
    sel = select_tests(make_project(tmp_path), ["conftest.py"])
    assert sel.run_all
    assert any("configuration" in r for r in sel.reasons_all)


def test_docs_are_ignored(tmp_path):
    sel = select_tests(make_project(tmp_path), ["README.md", "docs/guide.rst"])
    assert not sel.run_all
    assert sel.test_paths == []
    assert len(sel.ignored) == 2


def test_txt_fixture_widens_instead_of_being_ignored(tmp_path):
    # a .txt fixture is data a test may read, not documentation
    sel = select_tests(make_project(tmp_path), ["fixtures/data.txt"])
    assert sel.run_all
    assert sel.ignored == []


def make_src_layout_project(tmp_path):
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "__init__.py").write_text("")
    (tmp_path / "src" / "pkg" / "core.py").write_text("def f():\n    return 1\n")
    (tmp_path / "src" / "pkg" / "unused.py").write_text("def g():\n    return 2\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_core.py").write_text("from pkg import core\n")
    (tmp_path / "tests" / "test_unrelated.py").write_text("def test_ok():\n    assert True\n")
    return tmp_path


def test_src_layout_change_selects_dependents(tmp_path):
    sel = select_tests(make_src_layout_project(tmp_path), ["src/pkg/core.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_core.py"]


def test_src_layout_leaf_change_selects_nothing(tmp_path):
    sel = select_tests(make_src_layout_project(tmp_path), ["src/pkg/unused.py"])
    assert not sel.run_all
    assert sel.test_paths == []


def test_data_change_widens_to_full_run(tmp_path):
    sel = select_tests(make_project(tmp_path), ["fixtures/data.sql"])
    assert sel.run_all
    assert sel.unmapped == ["fixtures/data.sql"]


def test_ignore_noncode_flag(tmp_path):
    sel = select_tests(make_project(tmp_path), ["fixtures/data.sql"], ignore_noncode=True)
    assert not sel.run_all


def test_new_file_widens_to_full_run(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/brand_new.py"])
    assert sel.run_all


def test_list_test_files(tmp_path):
    assert list_test_files(make_project(tmp_path)) == [
        "tests/test_api.py", "tests/test_core.py", "tests/test_unrelated.py",
    ]


def test_changed_file_with_dynamic_import_widens(tmp_path):
    root = make_project(tmp_path)
    (root / "pkg" / "core.py").write_text("import importlib\nimportlib.import_module('x')\n")
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.run_all
    assert any("incomplete" in r for r in sel.reasons_all)


def test_deleted_test_file_widens_instead_of_selecting(tmp_path):
    sel = select_tests(make_project(tmp_path), ["tests/test_gone.py"])
    assert sel.run_all
    assert "tests/test_gone.py" in sel.unmapped
    assert "tests/test_gone.py" not in sel.tests


def test_deleted_status_widens_with_reason(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/core.py"], statuses={"pkg/core.py": "D"})
    assert sel.run_all
    assert any("deleted" in r for r in sel.reasons_all)


def test_added_status_widens_even_when_present(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/core.py"], statuses={"pkg/core.py": "A"})
    assert sel.run_all
    assert any("new file" in r for r in sel.reasons_all)


def test_modified_status_selects_normally(tmp_path):
    sel = select_tests(make_project(tmp_path), ["pkg/core.py"], statuses={"pkg/core.py": "M"})
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_api.py", "tests/test_core.py"]


def test_dotfile_paths_keep_their_dot(tmp_path):
    sel = select_tests(make_project(tmp_path), [".github/workflows/ci.yml"])
    assert sel.run_all
    assert any(".github/workflows/ci.yml" in r for r in sel.reasons_all)


def test_leading_dot_slash_is_stripped_once(tmp_path):
    sel = select_tests(make_project(tmp_path), ["./pkg/core.py"])
    assert sel.test_paths == ["tests/test_api.py", "tests/test_core.py"]


# --- pytest's own dependency channels -------------------------------------

FIXTURE_CONFTEST = (
    "import pytest\nfrom pkg.db import connect\n\n"
    "@pytest.fixture\ndef db():\n    return connect()\n"
)


def test_fixture_from_conftest_selects_tests_in_its_scope(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/db.py": "def connect():\n    return 1\n",
        "tests/conftest.py": FIXTURE_CONFTEST,
        "tests/test_users.py": "def test_users(db):\n    assert db == 1\n",
    })
    sel = select_tests(root, ["pkg/db.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_users.py"]  # conftest.py is not a test file
    assert sel.tests["tests/test_users.py"] == [
        "is in the scope of tests/conftest.py, which imports pkg/db.py (transitively)"
    ]


def test_nested_conftest_only_reaches_its_own_folder(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/db.py": "def connect():\n    return 1\n",
        "tests/api/conftest.py": FIXTURE_CONFTEST,
        "tests/api/test_orders.py": "def test_orders(db):\n    pass\n",
        "tests/web/test_pages.py": "def test_pages():\n    pass\n",
    })
    sel = select_tests(root, ["pkg/db.py"])
    assert sel.test_paths == ["tests/api/test_orders.py"]


def test_root_conftest_dependency_widens_to_full_run(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/db.py": "def connect():\n    return 1\n",
        "conftest.py": FIXTURE_CONFTEST,
        "tests/test_users.py": "def test_users(db):\n    pass\n",
    })
    sel = select_tests(root, ["pkg/db.py"])
    assert sel.run_all
    assert sel.reasons_all == [
        "conftest.py applies to every test and imports pkg/db.py (transitively)"
    ]


def test_parent_package_init_reaches_submodule_importers(make_tree):
    root = make_tree({
        "pkg/__init__.py": "import os\nos.environ.setdefault('MODE', 'ok')\n",
        "pkg/core.py": "import os\n\ndef mode():\n    return os.environ['MODE']\n",
        "tests/test_core.py": "from pkg.core import mode\n",
        "tests/test_other.py": "def test_other():\n    pass\n",
    })
    sel = select_tests(root, ["pkg/__init__.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_core.py"]


def test_pytest_plugins_strings_are_followed(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/testing/__init__.py": "",
        "pkg/testing/fixtures.py": "import pytest\n\n@pytest.fixture\ndef thing():\n    return 1\n",
        "conftest.py": "pytest_plugins = ['pkg.testing.fixtures']\n",
        "tests/test_a.py": "def test_a(thing):\n    pass\n",
    })
    sel = select_tests(root, ["pkg/testing/fixtures.py"])
    assert sel.run_all
    assert "conftest.py applies to every test" in sel.reasons_all[0]


def test_plugin_loaded_with_dash_p_widens(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\naddopts = -ra -p pkg.plugin\n",
        "pkg/__init__.py": "",
        "pkg/plugin.py": "def pytest_configure(config):\n    pass\n",
        "tests/test_a.py": "def test_a():\n    pass\n",
    })
    sel = select_tests(root, ["pkg/plugin.py"])
    assert sel.run_all
    assert sel.reasons_all == [
        "pkg/plugin.py is loaded for every test (-p pkg.plugin in pytest.ini) and changed"
    ]


def test_changed_helper_selects_importers_but_is_not_listed(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "tests/helpers.py": "def make():\n    return 1\n",
        "tests/test_a.py": "from tests.helpers import make\n",
    })
    sel = select_tests(root, ["tests/helpers.py"])
    assert sel.test_paths == ["tests/test_a.py"]


def test_python_files_setting_decides_what_is_a_test(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\npython_files = check_*.py\n",
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "tests/check_core.py": "from pkg import core\n",
        "tests/test_legacy.py": "from pkg import core\n",
    })
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.test_paths == ["tests/check_core.py"]
    assert list_test_files(root) == ["tests/check_core.py"]


def test_unreadable_pytest_config_stays_permissive_and_warns(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\npython_files = check_*.py\nthis line is not a setting\n",
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "tests/check_core.py": "from pkg import core\n",
        "tests/test_legacy.py": "from pkg import core\n",
    })
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.test_paths == ["tests/check_core.py", "tests/test_legacy.py"]
    assert any("could not read the pytest settings in pytest.ini" in w for w in sel.warnings)
