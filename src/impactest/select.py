"""Impact-based test selection.

Design rules:
- Static analysis first. A change is mapped through the import graph.
- Safe fallback: anything the graph cannot map (config, data, new or deleted
  files, unknown types) widens the selection instead of narrowing it.
- The optional LLM assist is additive: it can add tests, and only replaces the
  full-run fallback when the user explicitly asks for --llm-narrow.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .graph import build_graph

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
    if not rel.endswith(".py"):
        return False
    stem = Path(rel).stem
    if stem.startswith("test_") or stem.endswith("_test"):
        return True
    parts = Path(rel).parts
    return "tests" in parts or "test" in parts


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
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


def list_test_files(root: Path) -> list[str]:
    root = root.resolve()
    out = []
    for p in root.rglob("*.py"):
        rel = p.relative_to(root)
        if set(rel.parts) & SKIP_DIRS:
            continue
        if is_test_file(rel.as_posix()):
            out.append(rel.as_posix())
    return sorted(out)


def select_tests(root: Path, changed: list[str], *, ignore_noncode: bool = False,
                 statuses: "dict[str, str] | None" = None) -> Selection:
    """Select impacted tests.

    `statuses` optionally maps path -> git status letter (A/M/D/...). Added and
    deleted paths always widen to the full run: the graph describes the tree
    after the change, so their pre-change edges are unknowable statically.
    """
    root = root.resolve()
    graph = build_graph(root)
    module_to_rel = {m: p.relative_to(root).as_posix() for m, p in graph.module_to_file.items()}
    rel_to_module = {p.relative_to(root).as_posix(): m for p, m in graph.file_to_module.items()}

    sel = Selection()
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
                sel.add(rel, "test file changed")
                changed_modules.add(mod)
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
        impacted = graph.impacted_by(changed_modules)
        for mod in sorted(impacted):
            rel = module_to_rel.get(mod)
            if rel is None or not is_test_file(rel):
                continue
            sources = changed_modules & graph.dependency_closure(mod)
            for src in sorted(sources):
                src_rel = module_to_rel.get(src, src)
                if rel != src_rel:
                    sel.add(rel, f"imports {src_rel} (transitively)")

    if sel.unmapped:
        sel.widen_to_all(
            "unmapped changes the import graph cannot follow: " + ", ".join(sorted(sel.unmapped))
        )
    return sel
