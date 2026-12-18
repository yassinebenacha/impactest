"""Static import-graph builder for Python projects (stdlib only)."""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ImportGraph:
    root: Path
    file_to_module: dict[Path, str]
    module_to_file: dict[str, Path]
    imports: dict[str, set[str]] = field(default_factory=dict)  # module -> local modules it imports
    incomplete: set[str] = field(default_factory=set)  # modules whose imports we could not fully model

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
        """Local modules that an absolute import of `name` loads (empty if none)."""
        top = _longest_local(name, set(self.module_to_file))
        return {top} if top else set()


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


def _resolve_from_import(module: str, level: int, current_pkg: str) -> str:
    if level == 0:
        return module
    pkg_parts = current_pkg.split(".") if current_pkg else []
    keep = len(pkg_parts) - level + 1
    base = pkg_parts[:keep] if keep > 0 else []
    return ".".join(base + ([module] if module else []))


def _longest_local(name: str, local_names: set[str]) -> str:
    while name and name not in local_names:
        name = name.rsplit(".", 1)[0] if "." in name else ""
    return name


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


def build_graph(root: Path) -> ImportGraph:
    root = root.resolve()
    skip = {".git", "__pycache__", ".venv", "venv", "node_modules"}
    files = sorted(
        p for p in root.rglob("*.py") if not (set(p.relative_to(root).parts) & skip)
    )
    file_to_module = {p: module_name_for(p, root) for p in files}
    module_to_file = {m: p for p, m in file_to_module.items()}
    local_names = set(module_to_file)
    file_set = set(files)
    imports: dict[str, set[str]] = {}
    incomplete: set[str] = set()
    for path, mod in file_to_module.items():
        deps: set[str] = {
            file_to_module[init] for init in _parent_packages(path, root, file_set)
        } - {mod, ""}
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except (SyntaxError, ValueError):
            imports[mod] = deps
            incomplete.add(mod)
            continue
        pkg = mod if path.name == "__init__.py" else (mod.rsplit(".", 1)[0] if "." in mod else "")
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Name) and f.id == "__import__":
                    incomplete.add(mod)
                elif isinstance(f, ast.Attribute) and f.attr in ("import_module", "reload"):
                    incomplete.add(mod)
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = _resolve_from_import(node.module or "", node.level, pkg)
                if base:
                    names = [base] + [f"{base}.{a.name}" for a in node.names]
            else:
                plugins = _pytest_plugin_names(node)
                if plugins is None:  # computed pytest_plugins: edges unknown
                    incomplete.add(mod)
                else:
                    names = plugins
            for n in names:
                top = _longest_local(n, local_names)
                if top and top != mod:
                    deps.add(top)
        imports[mod] = deps
    return ImportGraph(root=root, file_to_module=file_to_module, module_to_file=module_to_file,
                       imports=imports, incomplete=incomplete)
