"""Changed-file detection from git output or unified diffs."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

_NAME_RE = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


def files_from_unified_diff(text: str) -> list[str]:
    """Extract changed paths (post-image) from a unified diff."""
    seen: list[str] = []
    for _a, b in _NAME_RE.findall(text):
        if b != "/dev/null" and b not in seen:
            seen.append(b)
    return seen


def files_from_git(root: Path, base: str = "HEAD") -> list[str]:
    return [path for _status, path in status_from_git(root, base)]


def status_from_git(root: Path, base: str = "HEAD") -> list[tuple[str, str]]:
    """(status, path) pairs from `git diff --name-status`.

    Status is one of A (added), M (modified), D (deleted), R (renamed, reported
    for the old path), T (type change) or C (copied).

    A ref that starts with "-" is rejected: git would read it as an option, so
    `--base=--output=/tmp/x` made git write a file instead of diffing.
    """
    if not base or base.startswith("-"):
        raise ValueError(f"invalid git ref {base!r}: a ref cannot start with '-'")
    out = subprocess.run(
        ["git", "diff", "--name-status", base],
        cwd=root, capture_output=True, text=True, check=True,
    )
    pairs: list[tuple[str, str]] = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status, paths = parts[0], parts[1:]
        code = status[0]
        if code in ("R", "C") and len(paths) == 2:
            pairs.append(("D", paths[0]))
            pairs.append(("A", paths[1]))
        else:
            pairs.append((code, paths[0]))
    return pairs


_NEW_RE = re.compile(r"^new file mode", re.MULTILINE)
_DEL_RE = re.compile(r"^deleted file mode", re.MULTILINE)


def status_from_unified_diff(text: str) -> list[tuple[str, str]]:
    """(status, path) pairs from a unified diff, best effort."""
    pairs: list[tuple[str, str]] = []
    for chunk in re.split(r"(?=^diff --git )", text, flags=re.MULTILINE):
        m = re.search(r"^diff --git a/\S+ b/(\S+)$", chunk, re.MULTILINE)
        if not m:
            continue
        path = m.group(1)
        if _DEL_RE.search(chunk):
            pairs.append(("D", path))
        elif _NEW_RE.search(chunk):
            pairs.append(("A", path))
        else:
            pairs.append(("M", path))
    return pairs
