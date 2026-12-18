"""Changed-file detection from git or from a unified diff."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path


class GitError(RuntimeError):
    """git could not report the changed files; the message says why."""


def _git(args: list[str], cwd: Path) -> str:
    # diff.relative=false: a user setting must not hide changes outside cwd.
    cmd = ["git", "-c", "diff.relative=false", "-c", "core.quotepath=false", *args]
    try:
        out = subprocess.run(cmd, cwd=cwd, capture_output=True, check=True)
    except FileNotFoundError:
        raise GitError("git is not installed or not on PATH") from None
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", "replace").strip() or f"exit status {exc.returncode}"
        raise GitError(f"'git {' '.join(args)}' failed: {detail}") from None
    return out.stdout.decode("utf-8", "surrogateescape")


def _relative_to(path: str, prefix: str) -> str:
    """Map a path relative to the repository top to one relative to `prefix`.

    `prefix` is --root relative to the top ("services/api/", or "" at the
    top). Paths outside it start with "../".
    """
    if path.startswith(prefix):
        return path[len(prefix):]
    up = prefix.rstrip("/").split("/")
    parts = path.split("/")
    common = 0
    while common < min(len(up), len(parts)) and up[common] == parts[common]:
        common += 1
    return "/".join([".."] * (len(up) - common) + parts[common:])


def status_from_git(root: Path, base: str = "HEAD", *, untracked: bool = True) -> list[tuple[str, str]]:
    """(status, path) pairs for every change between `base` and the working tree.

    Paths are relative to `root`, even when `root` is a subfolder of the
    repository; a change outside `root` starts with "../". Status is A (added),
    M (modified), D (deleted) or T (type change); a rename is reported as a
    deletion plus an addition. With `untracked`, files git does not track yet,
    and does not ignore, are reported as added.

    A ref that starts with "-" is rejected: git would read it as an option, so
    `--base=--output=/tmp/x` made git write a file instead of diffing.
    """
    if not base or base.startswith("-"):
        raise ValueError(f"invalid git ref {base!r}: a ref cannot start with '-'")
    root = Path(root)
    prefix = _git(["rev-parse", "--show-prefix"], root).strip()
    out = _git(["diff", "--name-status", "-z", "--no-renames", "--no-color", base, "--"], root)
    pairs: list[tuple[str, str]] = []
    tokens = out.split("\0")
    i = 0
    while i < len(tokens) and tokens[i]:
        code = tokens[i][0]
        if code in ("R", "C") and i + 2 < len(tokens):  # only if renames are detected anyway
            old, new = tokens[i + 1], tokens[i + 2]
            if code == "R":
                pairs.append(("D", old))
            pairs.append(("A", new))
            i += 3
        else:
            pairs.append((code, tokens[i + 1]))
            i += 2
    if untracked:
        # ":/" lists the whole repository even when run from a subfolder.
        out = _git(["ls-files", "--others", "--exclude-standard", "--full-name", "-z", "--", ":/"], root)
        pairs.extend(("A", path) for path in out.split("\0") if path)
    return [(status, _relative_to(path, prefix)) for status, path in pairs]


def files_from_git(root: Path, base: str = "HEAD") -> list[str]:
    return [path for _status, path in status_from_git(root, base)]


_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote(path: str) -> str:
    """Undo git's C-style quoting of unusual paths, as in "caf\\303\\251.py"."""
    if len(path) < 2 or path[0] != '"' or path[-1] != '"':
        return path
    body, out, i = path[1:-1], bytearray(), 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "01234567":
                digits = re.match(r"[0-7]{1,3}", body[i + 1:]).group(0)
                out.append(int(digits, 8) & 0xFF)
                i += 1 + len(digits)
                continue
            if nxt in _ESCAPES:
                out.append(_ESCAPES[nxt])
            else:
                out += nxt.encode("utf-8")
            i += 2
            continue
        out += ch.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


def _strip_prefix(path: str, prefix: str) -> str:
    return path[len(prefix):] if path.startswith(prefix) else path


_QUOTED = r'"(?:[^"\\]|\\.)*"'


def _header_paths(rest: str) -> "tuple[str, str] | None":
    """The two paths of a `diff --git <a> <b>` line, prefixes removed."""
    m = re.fullmatch(rf"({_QUOTED}) (.+)", rest) or re.fullmatch(rf"(.+?) ({_QUOTED})", rest)
    if m:
        a, b = _unquote(m.group(1)), _unquote(m.group(2))
    else:
        # Both unquoted. The two halves are the same path unless the file was
        # renamed, so splitting in the middle works even with spaces.
        half = (len(rest) - 1) // 2
        a, b = rest[:half], rest[half + 1:]
        if len(rest) % 2 == 0 or rest[half] != " " or _strip_prefix(a, "a/") != _strip_prefix(b, "b/"):
            parts = rest.split(" ")
            if len(parts) != 2:
                return None
            a, b = parts
    return _strip_prefix(a, "a/"), _strip_prefix(b, "b/")


def _side(value: str, prefix: str) -> "str | None":
    """The path on a ---/+++ line; None for /dev/null."""
    value = value.split("\t", 1)[0]  # git adds a tab after names with spaces
    if value == "/dev/null":
        return None
    return _strip_prefix(_unquote(value), prefix)


def _parse_unified(text: str) -> list[tuple[str, str, str]]:
    """(kind, old path, new path) per file: kind is A, D, M, R (rename) or C (copy)."""
    entries = []
    for chunk in re.split(r"(?m)^(?=diff --git )", text):
        if not chunk.startswith("diff --git "):
            continue
        lines = chunk.splitlines()
        header = lines[0][len("diff --git "):]
        kind, old, new = "M", None, None
        for line in lines[1:]:
            if line.startswith(("@@", "Binary files ", "GIT binary patch")):
                break  # past the header: hunk lines can start with "--- " too
            if line.startswith("new file mode"):
                kind = "A"
            elif line.startswith("deleted file mode"):
                kind = "D"
            elif line.startswith("rename from "):
                kind, old = "R", _unquote(line[len("rename from "):])
            elif line.startswith("rename to "):
                new = _unquote(line[len("rename to "):])
            elif line.startswith("copy from "):
                kind, old = "C", _unquote(line[len("copy from "):])
            elif line.startswith("copy to "):
                new = _unquote(line[len("copy to "):])
            elif line.startswith("--- "):
                old = old or _side(line[4:], "a/")
            elif line.startswith("+++ "):
                new = new or _side(line[4:], "b/")
        paths = _header_paths(header)
        if paths:
            old, new = old or paths[0], new or paths[1]
        if not (old or new):
            # Unreadable header: keep the raw text so the change cannot vanish;
            # it matches no file and widens the selection.
            old = new = header
        entries.append((kind, old or new, new or old))
    return entries


def status_from_unified_diff(text: str) -> list[tuple[str, str]]:
    """(status, path) pairs from a git-style unified diff.

    A rename is reported as a deletion of the old path plus an addition of
    the new one, and a copy as an addition, matching status_from_git.
    """
    pairs: list[tuple[str, str]] = []
    for kind, old, new in _parse_unified(text):
        if kind == "R":
            pairs += [("D", old), ("A", new)]
        elif kind == "C":
            pairs.append(("A", new))
        elif kind == "D":
            pairs.append(("D", old))
        else:
            pairs.append((kind, new))
    return pairs


def files_from_unified_diff(text: str) -> list[str]:
    """Changed paths (post-image; the old path for deletions) from a unified diff."""
    seen: list[str] = []
    for kind, old, new in _parse_unified(text):
        path = old if kind == "D" else new
        if path not in seen:
            seen.append(path)
    return seen
