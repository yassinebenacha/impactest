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


def test_incomplete_on_syntax_error_and_dynamic_import(tmp_path):
    (tmp_path / "bad.py").write_text("def broken(:\n")
    (tmp_path / "dyn.py").write_text("import importlib\nimportlib.import_module('x')\n")
    (tmp_path / "ok.py").write_text("A = 1\n")
    g = build_graph(tmp_path)
    assert "bad" in g.incomplete
    assert "dyn" in g.incomplete
    assert "ok" not in g.incomplete
