import sys

import pytest

from impactest.pytestconfig import DEFAULT_PYTHON_FILES, read_pytest_config


def test_no_config_uses_pytest_defaults(tmp_path):
    config = read_pytest_config(tmp_path)
    assert config.source is None
    assert config.python_files == list(DEFAULT_PYTHON_FILES)
    assert config.plugins == []
    assert config.error is None


def test_pytest_ini_settings(make_tree):
    root = make_tree({"pytest.ini": (
        "[pytest]\n"
        "python_files =\n    test_*.py\n    check_*.py\n"
        "addopts = -ra -p pkg.plugin -pother.plugin -p no:cacheprovider\n"
    )})
    config = read_pytest_config(root)
    assert config.source == "pytest.ini"
    assert config.python_files == ["test_*.py", "check_*.py"]
    assert config.plugins == ["pkg.plugin", "other.plugin"]


def test_pytest_ini_wins_even_without_a_pytest_section(make_tree):
    root = make_tree({
        "pytest.ini": "# empty on purpose\n",
        "setup.cfg": "[tool:pytest]\npython_files = check_*.py\n",
    })
    config = read_pytest_config(root)
    assert config.source == "pytest.ini"
    assert config.python_files == list(DEFAULT_PYTHON_FILES)


def test_tox_ini_and_setup_cfg_count_only_with_a_pytest_section(make_tree):
    root = make_tree({
        "tox.ini": "[tox]\nenvlist = py39\n",
        "setup.cfg": "[tool:pytest]\npython_files = check_*.py\n",
    })
    config = read_pytest_config(root)
    assert config.source == "setup.cfg"
    assert config.python_files == ["check_*.py"]


def test_pyproject_without_pytest_settings_is_skipped(make_tree):
    root = make_tree({
        "pyproject.toml": "[project]\nname = 'x'\ndependencies = ['pytest>=7']\n",
        "tox.ini": "[pytest]\npython_files = check_*.py\n",
    })
    assert read_pytest_config(root).source == "tox.ini"


def _has_toml_parser():
    if sys.version_info >= (3, 11):
        return True
    try:
        import tomli  # noqa: F401
    except ModuleNotFoundError:
        return False
    return True


@pytest.mark.skipif(not _has_toml_parser(), reason="needs tomllib or tomli")
def test_pyproject_ini_options(make_tree):
    root = make_tree({"pyproject.toml": (
        "[tool.pytest.ini_options]\n"
        'python_files = ["check_*.py"]\n'
        'addopts = "-p pkg.plugin"\n'
    )})
    config = read_pytest_config(root)
    assert config.source == "pyproject.toml"
    assert config.python_files == ["check_*.py"]
    assert config.plugins == ["pkg.plugin"]


def test_unreadable_config_reports_why(make_tree):
    root = make_tree({"pytest.ini": "[pytest]\nnot a setting\n"})
    config = read_pytest_config(root)
    assert config.source == "pytest.ini"
    assert config.python_files is None  # unknown: callers must stay permissive
    assert "invalid INI syntax" in config.error
