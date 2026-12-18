"""Read the pytest settings that change which tests impactest selects.

Only the configuration file in the --root directory is read, in pytest's order
of precedence: pytest.ini, .pytest.ini, pytest.toml, .pytest.toml,
pyproject.toml, tox.ini, setup.cfg. When that file exists but cannot be read,
`error` says why and selection falls back to its most permissive behaviour.
"""
from __future__ import annotations

import configparser
import shlex
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PYTHON_FILES = ("test_*.py", "*_test.py")


class _Unreadable(Exception):
    """The configuration file exists but its pytest settings cannot be read."""


@dataclass
class PytestConfig:
    source: "str | None" = None  # the file the settings came from, if any
    # Patterns of files pytest collects tests from; None when unknown.
    python_files: "list[str] | None" = field(default_factory=lambda: list(DEFAULT_PYTHON_FILES))
    plugins: list[str] = field(default_factory=list)  # modules loaded with -p in addopts
    pythonpath: list[str] = field(default_factory=list)  # folders pytest puts on sys.path
    testpaths: list[str] = field(default_factory=list)  # where a plain `pytest` looks; [] = everywhere
    error: "str | None" = None  # why the settings could not be read


# (file name, format, where the pytest settings live, counts even without them)
_CANDIDATES = (
    ("pytest.ini", "ini", "pytest", True),
    (".pytest.ini", "ini", "pytest", True),
    ("pytest.toml", "toml", "pytest", False),
    (".pytest.toml", "toml", "pytest", False),
    ("pyproject.toml", "toml", "tool.pytest", False),
    ("tox.ini", "ini", "pytest", False),
    ("setup.cfg", "ini", "tool:pytest", False),
)


def read_pytest_config(root: Path) -> PytestConfig:
    for name, kind, section, always in _CANDIDATES:
        path = root / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
            if kind == "ini":
                values = _ini_values(text, section, always)
            else:
                values = _toml_values(text, section)
            if values is None:
                continue
            return _from_values(name, values)
        except (OSError, UnicodeDecodeError, ValueError, _Unreadable) as exc:
            return PytestConfig(source=name, python_files=None, error=str(exc) or type(exc).__name__)
    return PytestConfig()


def _ini_values(text: str, section: str, always: bool) -> "dict | None":
    if f"[{section}]" not in text:
        return {} if always else None
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise _Unreadable(f"invalid INI syntax: {exc}") from None
    if not parser.has_section(section):
        return {} if always else None
    return dict(parser.items(section))


def _toml_values(text: str, section: str) -> "dict | None":
    if section == "tool.pytest" and "tool.pytest" not in text.replace(" ", ""):
        return None  # a pyproject.toml without pytest settings: no TOML parser needed
    data = _parse_toml(text)
    for key in section.split("."):
        data = data.get(key) if isinstance(data, dict) else None
    if not isinstance(data, dict):
        return None
    # [tool.pytest.ini_options] holds ini-style values; pytest 9 also reads
    # native TOML values straight from [tool.pytest].
    inner = data.get("ini_options")
    return inner if isinstance(inner, dict) else data


def _parse_toml(text: str) -> dict:
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        try:
            import tomli as tomllib  # installed alongside pytest on older Pythons
        except ModuleNotFoundError:
            raise _Unreadable("reading TOML needs Python 3.11+ or the tomli package") from None
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise _Unreadable(f"invalid TOML: {exc}") from None


def _as_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return value.split()
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value]
    raise _Unreadable(f"unexpected value {value!r}")


def _as_args(value: object) -> list[str]:
    if isinstance(value, str):
        return shlex.split(value)
    return _as_list(value)


def _plugins_from_addopts(args: list[str]) -> list[str]:
    plugins = []
    for i, arg in enumerate(args):
        name = None
        if arg == "-p" and i + 1 < len(args):
            name = args[i + 1]
        elif arg.startswith("-p") and len(arg) > 2:
            name = arg[2:]
        if name and not name.startswith("no:"):
            plugins.append(name)
    return plugins


def _folder(entry: str) -> str:
    """A configured folder as a posix path relative to the root ('' for the root)."""
    entry = entry.replace("\\", "/").strip()
    while entry.startswith("./"):
        entry = entry[2:]
    entry = entry.rstrip("/")
    return "" if entry == "." else entry


def _from_values(source: str, values: dict) -> PytestConfig:
    config = PytestConfig(source=source)
    if "python_files" in values:
        config.python_files = _as_list(values["python_files"])
    config.plugins = _plugins_from_addopts(_as_args(values.get("addopts")))
    config.pythonpath = [_folder(p) for p in _as_list(values.get("pythonpath"))]
    config.testpaths = [_folder(p) for p in _as_list(values.get("testpaths"))]
    return config
