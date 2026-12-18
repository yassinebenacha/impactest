"""Static import-graph builder for Python projects (stdlib only).

Each file has a canonical module name: its path relative to the root, with a
leading ``src/`` dropped. Imports are resolved against every name a file can be
imported under, so that nothing that may be loaded is missed:

- the canonical name, and the plain root-relative name (root on sys.path);
- the name relative to each folder in pytest's ``pythonpath`` setting;
- the name relative to the file's nearest folder that is not a package. That is
  how a project imports its code when that folder is on sys.path (a
  ``backend/`` folder, a sample project in ``examples/``), and pytest puts
  test folders without ``__init__.py`` on sys.path itself.

Matching more than one file adds an edge to each: over-selection is safe,
a missed edge is not.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules"}


@dataclass
class ImportGraph:
    root: Path
    file_to_module: dict[Path, str]
    module_to_file: dict[str, Path]
    imports: dict[str, set[str]] = field(default_factory=dict)  # module -> local modules it imports
    incomplete: set[str] = field(default_factory=set)  # modules whose imports we could not fully model
    unparsable: dict[str, str] = field(default_factory=dict)  # module -> why it could not be parsed
    names: dict[str, set[str]] = field(default_factory=dict)  # import name -> modules it can load

    def dependents(self) -> dict[str, set[str]]:
        """module -> modules that import it."""
        rev: dict[str, set[str]] = {m: set() for m in self.imports}
        for mod, deps in self.imports.items():
            for d in deps:
                rev.setdefault(d, set()).add(mod)
        return rev

    def impacted_by(self, modules: set[str]) -> set[str]:
        """All local modules that transitively import any of `modules` (inclusive)."""
        rev = self.dependents()
        seen: set[str] = set()
        stack = list(modules)
        while stack:
            m = stack.pop()
            if m in seen:
                continue
            seen.add(m)
            stack.extend(rev.get(m, ()))
        return seen

    def dependency_closure(self, module: str) -> set[str]:
        """All local modules `module` transitively imports."""
        seen: set[str] = set()
        stack = [module]
        while stack:
            m = stack.pop()
            for d in self.imports.get(m, ()):
                if d not in seen:
                    seen.add(d)
                    stack.append(d)
        return seen

    def resolve(self, name: str) -> set[str]:
        """Local modules that an absolute import of `name` loads (empty if none).

        The longest prefix of `name` that names a local module wins, as in
        `import pkg.core.thing`, where `thing` is a function in pkg/core.py.
        """
        while name:
            hit = self.names.get(name)
            if hit:
                return set(hit)
            name = name.rpartition(".")[0]
        return set()


def module_name_for(path: Path, root: Path) -> str:
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    # A top-level src/ directory is the conventional source root (src layout):
    # name modules relative to it so `import pkg.mod` in tests resolves.
    if len(parts) > 1 and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _dotted(parts: "tuple[str, ...]") -> str:
    names = list(parts)
    names[-1] = names[-1][: -len(".py")]
    if names[-1] == "__init__":
        names.pop()
    return ".".join(names)


def _import_names(parts: "tuple[str, ...]", packages: "set[tuple[str, ...]]",
                  pythonpath: "list[tuple[str, ...]]") -> set[str]:
    """Every dotted name the file at `parts` (relative to the root) can be imported as."""
    names = {_dotted(parts)}
    if len(parts) > 1 and parts[0] == "src":
        names.add(_dotted(parts[1:]))
    for folder in pythonpath:
        if len(parts) > len(folder) and parts[: len(folder)] == folder:
            names.add(_dotted(parts[len(folder):]))
    folder = parts[:-1]
    while folder and folder in packages:  # climb to the nearest non-package folder
        folder = folder[:-1]
    names.add(_dotted(parts[len(folder):]))
    names.discard("")
    return names


def _resolve_from_import(module: str, level: int, current_pkg: str) -> str:
    if level == 0:
        return module
    pkg_parts = current_pkg.split(".") if current_pkg else []
    keep = len(pkg_parts) - level + 1
    base = pkg_parts[:keep] if keep > 0 else []
    return ".".join(base + ([module] if module else []))


def _parent_packages(path: Path, root: Path, files: set[Path]) -> list[Path]:
    """The __init__.py files Python runs before it imports `path`, innermost first.

    `from pkg.core import f` runs pkg/__init__.py before pkg/core.py, so a
    change to the package's __init__.py can change what the importer sees.
    """
    found = []
    folder = path.parent.parent if path.name == "__init__.py" else path.parent
    while True:
        init = folder / "__init__.py"
        if init not in files:
            break
        found.append(init)
        if folder == root:
            break
        folder = folder.parent
    return found


def _pytest_plugin_names(node: ast.AST) -> "list[str] | None":
    """Modules named by a `pytest_plugins = ...` assignment.

    Returns [] when `node` does not assign pytest_plugins, and None when it
    does but the value is not a literal string or list of strings.
    """
    if isinstance(node, ast.Assign):
        targets, value = node.targets, node.value
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets, value = [node.target], node.value
    else:
        return []
    if not any(isinstance(t, ast.Name) and t.id == "pytest_plugins" for t in targets):
        return []
    if value is None:
        return []
    items = value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value]
    names = [i.value for i in items if isinstance(i, ast.Constant) and isinstance(i.value, str)]
    return names if len(names) == len(items) else None


def _describe_parse_error(exc: Exception) -> str:
    if isinstance(exc, SyntaxError):
        where = f", line {exc.lineno}" if exc.lineno else ""
        return f"{type(exc).__name__}: {exc.msg}{where}"
    return f"{type(exc).__name__}: {exc}"


def _scan(tree: ast.AST, mod: str, pkg: str, graph: ImportGraph, deps: set[str]) -> None:
    """Add the local modules `tree` imports to `deps`."""
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Name) and f.id == "__import__":
                graph.incomplete.add(mod)
            elif isinstance(f, ast.Attribute) and f.attr in ("import_module", "reload"):
                graph.incomplete.add(mod)
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from_import(node.module or "", node.level, pkg)
            if base:
                names = [base] + [f"{base}.{a.name}" for a in node.names]
        else:
            plugins = _pytest_plugin_names(node)
            if plugins is None:  # computed pytest_plugins: edges unknown
                graph.incomplete.add(mod)
            else:
                names = plugins
        for n in names:
            deps.update(graph.resolve(n))


def build_graph(root: Path, pythonpath: "list[str] | None" = None) -> ImportGraph:
    """Build the import graph of every .py file under `root`.

    `pythonpath` lists folders (relative to `root`) that are on sys.path when
    the tests run, as pytest's `pythonpath` setting does.
    """
    root = root.resolve()
    files = sorted(
        p for p in root.rglob("*.py") if not (set(p.relative_to(root).parts) & SKIP_DIRS)
    )
    rel_parts = {p: p.relative_to(root).parts for p in files}
    file_to_module = {p: module_name_for(p, root) for p in files}
    module_to_file = {m: p for p, m in file_to_module.items()}
    packages = {parts[:-1] for parts in rel_parts.values() if parts[-1] == "__init__.py"}
    extra_roots = []
    for entry in pythonpath or []:
        folder = PurePosixPath(entry)
        if folder.parts and not folder.is_absolute() and ".." not in folder.parts:
            extra_roots.append(folder.parts)

    graph = ImportGraph(root=root, file_to_module=file_to_module, module_to_file=module_to_file)
    for path, parts in rel_parts.items():
        mod = file_to_module[path]
        if mod:
            for name in _import_names(parts, packages, extra_roots):
                graph.names.setdefault(name, set()).add(mod)

    file_set = set(files)
    for path, mod in file_to_module.items():
        # setdefault: two files can share a module name (foo.py and
        # foo/__init__.py); keep the edges of both instead of the last one.
        deps = graph.imports.setdefault(mod, set())
        deps.update(file_to_module[init] for init in _parent_packages(path, root, file_set))
        try:
            # Bytes, not text: the parser then honours a UTF-8 byte-order mark
            # and `# -*- coding: ... -*-` lines exactly as Python does.
            tree = ast.parse(path.read_bytes(), filename=str(path))
        except (SyntaxError, ValueError, RecursionError, OSError) as exc:
            graph.incomplete.add(mod)
            graph.unparsable[mod] = _describe_parse_error(exc)
        else:
            pkg = mod if path.name == "__init__.py" else mod.rpartition(".")[0]
            _scan(tree, mod, pkg, graph, deps)
        deps.discard(mod)
        deps.discard("")
    return graph
