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
    out = subprocess.run(
        ["git", "diff", "--name-only", base],
        cwd=root, capture_output=True, text=True, check=True,
    )
    return [line for line in out.stdout.splitlines() if line.strip()]
