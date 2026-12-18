"""Impact-based test selection.

Design rules:
- Static analysis first. A change is mapped through the import graph, which
  also follows what pytest loads on its own: fixtures and hooks from
  conftest.py files, plugins named in pytest_plugins or with -p, and the
  parent packages Python runs before a module.
- Safe fallback: anything the graph cannot map (config, data, new or deleted
  files, unknown types) widens the selection instead of narrowing it.
- The optional LLM assist is additive: it can add tests, and only replaces the
  full-run fallback when the user explicitly asks for --llm-narrow.
"""
from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path

from .graph import ImportGraph, build_graph
from .pytestconfig import PytestConfig, read_pytest_config

CONFIG_NAMES = {
    "conftest.py", "pytest.ini", "tox.ini", "noxfile.py",
    "setup.cfg", "pyproject.toml", "setup.py",
}
CONFIG_PREFIXES = ("requirements", ".pre-commit-config")
DOC_SUFFIXES = {".md", ".rst", ".adoc"}
NONCODE_SUFFIXES = {
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".sql", ".csv", ".txt", ".html", ".css", ".js", ".ts", ".xml",
}

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}


def is_test_file(rel: str) -> bool:
    """Whether `rel` looks like test code (named like a test, or under tests/)."""
    if not rel.endswith(".py"):
        return False
    stem = Path(rel).stem
    if stem.startswith("test_") or stem.endswith("_test"):
        return True
    parts = Path(rel).parts
    return "tests" in parts or "test" in parts


def is_collectable(rel: str, config: "PytestConfig | None" = None) -> bool:
    """Whether pytest collects tests from `rel`, a posix path relative to the root.

    Uses the project's `python_files` setting (pytest's default is
    test_*.py and *_test.py). conftest.py and __init__.py hold no tests, and
    helpers such as tests/helpers.py are not collected; their changes still
    reach the tests that import them. If the pytest settings could not be
    read, every file that looks like test code counts, so nothing is lost.
    """
    name = posixpath.basename(rel)
    if not name.endswith(".py") or name in ("conftest.py", "__init__.py"):
        return False
    patterns = (config or PytestConfig()).python_files
    if patterns is None:
        return is_test_file(rel)
    for pattern in patterns:
        if "/" in pattern:  # pytest matches these against the whole path
            if fnmatch(rel, pattern) or fnmatch(rel, "*/" + pattern):
                return True
        elif fnmatch(name, pattern):
            return True
    return False


def _classify(rel: str) -> str:
    name = Path(rel).name
    suffix = Path(rel).suffix
    if name in CONFIG_NAMES or name.startswith(CONFIG_PREFIXES):
        return "config"
    if suffix == ".py":
        return "test" if is_test_file(rel) else "code"
    if suffix in DOC_SUFFIXES:
        return "doc"
    if suffix in NONCODE_SUFFIXES:
        return "noncode"
    return "unknown"


@dataclass
class Selection:
    tests: dict[str, list[str]] = field(default_factory=dict)  # rel path -> reasons
    run_all: bool = False
    reasons_all: list[str] = field(default_factory=list)
    unmapped: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)
    llm_narrowed: bool = False  # the full-run fallback was disabled by --llm-narrow
    warnings: list[str] = field(default_factory=list)  # things the user should know

    def add(self, rel: str, reason: str) -> None:
        bucket = self.tests.setdefault(rel, [])
        if reason not in bucket:
            bucket.append(reason)

    @property
    def test_paths(self) -> list[str]:
        return sorted(self.tests)

    def widen_to_all(self, reason: str) -> None:
        self.run_all = True
        if reason not in self.reasons_all:
            self.reasons_all.append(reason)

    def to_dict(self) -> dict:
        return {
            "run_all": self.run_all,
            "reasons_all": self.reasons_all,
            "tests": self.tests,
            "unmapped": self.unmapped,
            "ignored": self.ignored,
            "llm_narrowed": self.llm_narrowed,
            "warnings": self.warnings,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


def list_test_files(root: Path) -> list[str]:
    """Every file under `root` that pytest collects tests from."""
    root = root.resolve()
    config = read_pytest_config(root)
    out = []
    for p in root.rglob("*.py"):
        rel = p.relative_to(root)
        if set(rel.parts) & SKIP_DIRS:
            continue
        if is_collectable(rel.as_posix(), config):
            out.append(rel.as_posix())
    return sorted(out)


def _via(rel: str, sources: list[str]) -> str:
    """'changed', 'imports a.py (transitively)' or both, for a reason string."""
    others = [s for s in sources if s != rel]
    parts = ["changed"] if len(others) < len(sources) else []
    if others:
        parts.append("imports " + ", ".join(others) + " (transitively)")
    return " and ".join(parts)


def _add_impacted(sel: Selection, graph: ImportGraph, config: PytestConfig,
                  changed: set[str], module_to_rel: dict[str, str]) -> None:
    """Select the tests that can observe a change to the `changed` modules."""
    impacted = graph.impacted_by(changed)
    tests = {m: r for m, r in module_to_rel.items() if is_collectable(r, config)}

    def sources(mod: str) -> list[str]:
        """Changed files `mod` depends on, itself included."""
        found = changed & (graph.dependency_closure(mod) | {mod})
        return sorted(module_to_rel.get(m, m) for m in found)

    for mod in sorted(impacted):
        rel = module_to_rel.get(mod)
        if rel is None:
            continue
        if mod in tests:
            for src_rel in sources(mod):
                if src_rel != rel:
                    sel.add(rel, f"imports {src_rel} (transitively)")
        if posixpath.basename(rel) == "conftest.py":
            # A test never imports its conftest.py, but pytest gives every test
            # below the conftest's folder its fixtures and hooks.
            scope = posixpath.dirname(rel)
            via = _via(rel, sources(mod))
            if not scope:
                sel.widen_to_all(f"{rel} applies to every test and {via}")
                continue
            for test_rel in sorted(tests.values()):
                if test_rel.startswith(scope + "/"):
                    sel.add(test_rel, f"is in the scope of {rel}, which {via}")

    for name in config.plugins:
        for mod in sorted(graph.resolve(name) & impacted):
            rel = module_to_rel.get(mod, mod)
            sel.widen_to_all(
                f"{rel} is loaded for every test (-p {name} in {config.source}) "
                f"and {_via(rel, sources(mod))}"
            )


def select_tests(root: Path, changed: list[str], *, ignore_noncode: bool = False,
                 statuses: "dict[str, str] | None" = None) -> Selection:
    """Select impacted tests.

    `statuses` optionally maps path -> git status letter (A/M/D/...). Added and
    deleted paths always widen to the full run: the graph describes the tree
    after the change, so their pre-change edges are unknowable statically.
    """
    root = root.resolve()
    config = read_pytest_config(root)
    graph = build_graph(root)
    module_to_rel = {m: p.relative_to(root).as_posix() for m, p in graph.module_to_file.items()}
    rel_to_module = {p.relative_to(root).as_posix(): m for p, m in graph.file_to_module.items()}

    sel = Selection()
    if config.error:
        sel.warnings.append(
            f"could not read the pytest settings in {config.source} ({config.error}); "
            "every file under tests/ or named test_*.py or *_test.py counts as a test "
            "file, and plugins loaded with -p are not followed"
        )
    statuses = statuses or {}
    changed_modules: set[str] = set()
    for raw in changed:
        rel = raw.strip()
        if rel.startswith("./"):
            rel = rel[2:]  # strip one leading ./, so .github/... keeps its dot
        if not rel:
            continue
        st = statuses.get(rel)
        if st == "D":
            sel.widen_to_all(f"{rel}: file deleted, pre-change dependents unknown")
            continue
        if st == "A" and _classify(rel) in ("code", "test", "config"):
            sel.widen_to_all(f"{rel}: new file, no pre-change import edges")
            continue
        kind = _classify(rel)
        if kind == "config":
            sel.widen_to_all(f"{rel}: test configuration changed")
        elif kind == "doc":
            sel.ignored.append(rel)
        elif kind == "test":
            mod = rel_to_module.get(rel)
            if mod is None:
                sel.unmapped.append(rel)  # deleted or unparsable test file
            else:
                if is_collectable(rel, config):
                    sel.add(rel, "test file changed")
                changed_modules.add(mod)  # helpers still reach their importers
        elif kind == "code":
            mod = rel_to_module.get(rel)
            if mod is None:
                sel.unmapped.append(rel)  # new or deleted module
            else:
                changed_modules.add(mod)
        elif kind == "noncode" and ignore_noncode:
            sel.ignored.append(rel)
        else:  # noncode without ignore flag, or unknown
            sel.unmapped.append(rel)

    incomplete_changed = sorted(changed_modules & graph.incomplete)
    if incomplete_changed:
        rels = [module_to_rel.get(m, m) for m in incomplete_changed]
        sel.widen_to_all(
            "import graph is incomplete for changed file(s) "
            + ", ".join(rels)
            + " (syntax error or dynamic import)"
        )
    if changed_modules:
        _add_impacted(sel, graph, config, changed_modules, module_to_rel)

    if sel.unmapped:
        sel.widen_to_all(
            "unmapped changes the import graph cannot follow: " + ", ".join(sorted(sel.unmapped))
        )
    return sel
