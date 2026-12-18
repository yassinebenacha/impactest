import pytest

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


@pytest.mark.parametrize("name", ["pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml"])
def test_every_pytest_config_file_is_configuration(tmp_path, name):
    # --ignore-noncode skips data files, never the pytest settings
    sel = select_tests(make_project(tmp_path), [name], ignore_noncode=True)
    assert sel.run_all
    assert sel.reasons_all == [f"{name}: test configuration changed"]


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


def test_impacted_tests_outside_testpaths_are_set_aside(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\ntestpaths = tests\n",
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "tests/test_core.py": "from pkg import core\n",
        "examples/demo/tests/test_demo.py": "from pkg import core\n",
    })
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.test_paths == ["tests/test_core.py"]
    assert list(sel.outside_testpaths) == ["examples/demo/tests/test_demo.py"]
    assert list_test_files(root) == ["tests/test_core.py"]


def test_testpaths_globs(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\ntestpaths = services/*/tests\n",
        "services/api/tests/test_a.py": "",
        "tools/test_b.py": "",
    })
    sel = select_tests(root, ["services/api/tests/test_a.py", "tools/test_b.py"])
    assert sel.test_paths == ["services/api/tests/test_a.py"]
    assert list(sel.outside_testpaths) == ["tools/test_b.py"]


# --- changes outside --root -----------------------------------------------

def test_change_outside_root_widens(tmp_path):
    sel = select_tests(make_project(tmp_path), ["../web/app.js", "pkg/core.py"])
    assert sel.run_all
    assert sel.reasons_all == [
        "../web/app.js: changed outside --root; impactest cannot tell whether "
        "tests under the root depend on it"
    ]
    assert sel.test_paths == ["tests/test_api.py", "tests/test_core.py"]


def test_docs_outside_root_are_ignored(tmp_path):
    sel = select_tests(make_project(tmp_path), ["../docs/guide.md", "pkg/core.py"])
    assert not sel.run_all
    assert sel.ignored == ["../docs/guide.md"]


# --- edges are never dropped silently -------------------------------------

def test_test_file_saved_with_a_bom_is_selected(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/core.py": "def f():\n    return 1\n",
        "tests/test_core.py": "\ufefffrom pkg.core import f\n".encode("utf-8"),
    })
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.test_paths == ["tests/test_core.py"]
    assert sel.warnings == []


def test_unparsable_test_file_is_selected_for_any_change(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "pkg/other.py": "Y = 1\n",
        "tests/test_new_syntax.py": "def f(:\n    pass\n",
        "tests/test_core.py": "from pkg import core\n",
    })
    sel = select_tests(root, ["pkg/other.py"])
    assert not sel.run_all
    assert sel.test_paths == ["tests/test_new_syntax.py"]
    assert sel.tests["tests/test_new_syntax.py"] == ["could not be parsed, so its imports are unknown"]
    assert len(sel.warnings) == 1
    assert "could not parse tests/test_new_syntax.py (SyntaxError" in sel.warnings[0]
    assert "run impactest with the project's Python" in sel.warnings[0]


def test_tests_importing_an_unparsable_module_are_selected(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "pkg/api.py": "from pkg import core\ndef route(x):\n    match x\n",  # broken here
        "tests/test_api.py": "from pkg import api\n",
        "tests/test_unrelated.py": "def test_ok():\n    pass\n",
    })
    sel = select_tests(root, ["pkg/core.py"])
    assert sel.test_paths == ["tests/test_api.py"]
    assert sel.tests["tests/test_api.py"] == [
        "imports pkg/api.py, which could not be parsed (its imports are unknown)"
    ]


def test_unparsable_files_do_not_matter_without_a_code_change(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "tests/test_broken.py": "def f(:\n",
    })
    sel = select_tests(root, ["README.md"])
    assert not sel.run_all and sel.test_paths == [] and sel.warnings == []


def test_project_below_the_root_resolves_its_own_imports(make_tree):
    # The audit case: examples/sample_repo imports `shop.cart`, not
    # `examples.sample_repo.shop.cart`, and used to select nothing.
    root = make_tree({
        "examples/sample_repo/shop/__init__.py": "",
        "examples/sample_repo/shop/pricing.py": "def apply_discount(p, d):\n    return p\n",
        "examples/sample_repo/shop/cart.py": "from shop.pricing import apply_discount\n",
        "examples/sample_repo/tests/test_cart.py": "from shop.cart import Cart\n",
        "examples/sample_repo/tests/test_pricing.py": "from shop.pricing import apply_discount\n",
        "examples/sample_repo/tests/test_shipping.py": "def test_ok():\n    pass\n",
    })
    sel = select_tests(root, ["examples/sample_repo/shop/pricing.py"])
    assert not sel.run_all
    assert sel.test_paths == [
        "examples/sample_repo/tests/test_cart.py",
        "examples/sample_repo/tests/test_pricing.py",
    ]


def test_pythonpath_setting_is_used(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\npythonpath = backend\n",
        "backend/app/models.py": "class User:\n    pass\n",  # namespace package
        "tests/test_models.py": "from app.models import User\n",
    })
    sel = select_tests(root, ["backend/app/models.py"])
    assert sel.test_paths == ["tests/test_models.py"]


def test_root_init_py_widens_to_full_run(make_tree):
    root = make_tree({
        "__init__.py": "X = 1\n",
        "tests/__init__.py": "",
        "tests/test_a.py": "def test_a():\n    pass\n",
    })
    sel = select_tests(root, ["__init__.py"])
    assert sel.run_all
    assert "makes the source root a package" in sel.reasons_all[0]


def test_changed_test_outside_tests_folder_selects_itself(make_tree):
    root = make_tree({
        "pytest.ini": "[pytest]\npython_files = check_*.py\n",
        "checks/check_api.py": "def test_api():\n    pass\n",
    })
    sel = select_tests(root, ["checks/check_api.py"])
    assert sel.tests == {"checks/check_api.py": ["test file changed"]}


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
