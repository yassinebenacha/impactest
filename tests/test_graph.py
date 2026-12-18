from impactest.graph import build_graph


def make_project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "a.py").write_text("X = 1\n")
    (tmp_path / "pkg" / "b.py").write_text("from pkg import a\nfrom . import a as a2\n")
    (tmp_path / "pkg" / "c.py").write_text("import pkg.b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("from pkg import a\n")
    (tmp_path / "tests" / "test_c.py").write_text("import pkg.c\n")
    return tmp_path


def test_import_graph_edges(tmp_path):
    g = build_graph(make_project(tmp_path))
    assert "pkg.a" in g.imports["pkg.b"]
    assert "pkg.b" in g.imports["pkg.c"]
    assert "pkg.a" in g.imports["tests.test_a"]


def test_impacted_by_transitive(tmp_path):
    g = build_graph(make_project(tmp_path))
    impacted = g.impacted_by({"pkg.a"})
    assert {"pkg.a", "pkg.b", "pkg.c", "tests.test_a", "tests.test_c"} <= impacted
    assert g.impacted_by({"pkg.c"}) == {"pkg.c", "tests.test_c"}


def test_dependency_closure(tmp_path):
    g = build_graph(make_project(tmp_path))
    assert g.dependency_closure("tests.test_c") >= {"pkg.c", "pkg.b", "pkg.a"}


def test_modules_depend_on_their_parent_packages(tmp_path):
    g = build_graph(make_project(tmp_path))
    assert "pkg" in g.imports["pkg.a"]  # pkg/__init__.py runs before pkg/a.py
    assert "pkg" in g.dependency_closure("tests.test_c")


def test_pytest_plugins_literals_become_edges(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/fixtures.py": "",
        "pkg/more.py": "",
        "conftest.py": "pytest_plugins = ['pkg.fixtures', 'pkg.more']\n",
        "other/conftest.py": "pytest_plugins = 'pkg.fixtures'\n",
        "computed/conftest.py": "pytest_plugins = [n for n in ['pkg.more']]\n",
    })
    g = build_graph(root)
    assert {"pkg.fixtures", "pkg.more"} <= g.imports["conftest"]
    assert "pkg.fixtures" in g.imports["other.conftest"]
    assert "computed.conftest" in g.incomplete


def test_bom_and_coding_cookie_files_keep_their_edges(make_tree):
    root = make_tree({
        "pkg/__init__.py": "",
        "pkg/core.py": "X = 1\n",
        "tests/test_bom.py": "\ufefffrom pkg import core\n".encode("utf-8"),
        "tests/test_latin1.py": "# -*- coding: latin-1 -*-\nfrom pkg import core\nS = 'caf\xe9'\n".encode("latin-1"),
    })
    g = build_graph(root)
    assert "pkg.core" in g.imports["tests.test_bom"]
    assert "pkg.core" in g.imports["tests.test_latin1"]
    assert g.unparsable == {}


def test_unparsable_file_is_recorded_with_the_reason(make_tree):
    root = make_tree({"pkg/__init__.py": "", "pkg/broken.py": "def f(:\n    pass\n"})
    g = build_graph(root)
    assert g.unparsable["pkg.broken"].startswith("SyntaxError")
    assert "line 1" in g.unparsable["pkg.broken"]
    assert "pkg" in g.imports["pkg.broken"]  # parent packages are still known


def test_imports_resolve_from_the_nearest_non_package_folder(make_tree):
    # pythonpath = backend style: tests import `app.models`, not `backend.app.models`
    root = make_tree({
        "backend/app/__init__.py": "",
        "backend/app/models.py": "class User:\n    pass\n",
        "backend/tests/test_models.py": "from app.models import User\n",
        "backend/tests/helpers.py": "",
        "backend/tests/test_helpers.py": "import helpers\n",
    })
    g = build_graph(root)
    assert "backend.app.models" in g.imports["backend.tests.test_models"]
    assert "backend.tests.helpers" in g.imports["backend.tests.test_helpers"]


def test_pythonpath_folders_resolve_namespace_packages(make_tree):
    # app/ has no __init__.py, so only the pythonpath setting explains `app.models`
    files = {
        "backend/app/models.py": "class User:\n    pass\n",
        "tests/test_models.py": "from app.models import User\n",
    }
    assert "backend.app.models" not in build_graph(make_tree(files)).imports["tests.test_models"]
    g = build_graph(make_tree(files), pythonpath=["backend"])
    assert "backend.app.models" in g.imports["tests.test_models"]


def test_files_sharing_a_module_name_keep_all_edges(make_tree):
    root = make_tree({
        "a.py": "", "b.py": "",
        "foo.py": "import a\n",
        "foo/__init__.py": "import b\n",
    })
    g = build_graph(root)
    assert {"a", "b"} <= g.imports["foo"]


def test_incomplete_on_syntax_error_and_dynamic_import(tmp_path):
    (tmp_path / "bad.py").write_text("def broken(:\n")
    (tmp_path / "dyn.py").write_text("import importlib\nimportlib.import_module('x')\n")
    (tmp_path / "ok.py").write_text("A = 1\n")
    g = build_graph(tmp_path)
    assert "bad" in g.incomplete
    assert "dyn" in g.incomplete
    assert "ok" not in g.incomplete
