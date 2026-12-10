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
