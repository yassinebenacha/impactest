import subprocess

import pytest

from impactest.diff import (
    GitError, files_from_unified_diff, status_from_git, status_from_unified_diff,
)

SAMPLE = """diff --git a/pkg/a.py b/pkg/a.py
index 111..222 100644
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -1 +1 @@
-X = 1
+X = 2
diff --git a/README.md b/README.md
index 333..444 100644
--- a/README.md
+++ b/README.md
@@ -1 +1 @@
-old
+new
"""


def test_files_from_unified_diff():
    assert files_from_unified_diff(SAMPLE) == ["pkg/a.py", "README.md"]


def test_status_from_unified_diff():
    assert status_from_unified_diff(SAMPLE) == [("M", "pkg/a.py"), ("M", "README.md")]
    new = "diff --git a/x.py b/x.py\nnew file mode 100644\nindex 000..111\n--- /dev/null\n+++ b/x.py\n@@ -0,0 +1 @@\n+A=1\n"
    assert status_from_unified_diff(new) == [("A", "x.py")]
    gone = "diff --git a/y.py b/y.py\ndeleted file mode 100644\nindex 111..000\n--- a/y.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-A=1\n"
    assert status_from_unified_diff(gone) == [("D", "y.py")]


def test_rename_is_a_deletion_plus_an_addition():
    diff = (
        "diff --git a/pkg/old.py b/pkg/new.py\n"
        "similarity index 100%\n"
        "rename from pkg/old.py\n"
        "rename to pkg/new.py\n"
    )
    assert status_from_unified_diff(diff) == [("D", "pkg/old.py"), ("A", "pkg/new.py")]
    assert files_from_unified_diff(diff) == ["pkg/new.py"]


def test_rename_with_spaces_and_edits():
    diff = (
        "diff --git a/old name.py b/new name.py\n"
        "similarity index 90%\n"
        "rename from old name.py\n"
        "rename to new name.py\n"
        "index 1..2 100644\n"
        "--- a/old name.py\t\n"
        "+++ b/new name.py\t\n"
        "@@ -1 +1 @@\n-X = 1\n+X = 2\n"
    )
    assert status_from_unified_diff(diff) == [("D", "old name.py"), ("A", "new name.py")]


def test_copy_is_an_addition():
    diff = "diff --git a/a.py b/b.py\nsimilarity index 100%\ncopy from a.py\ncopy to b.py\n"
    assert status_from_unified_diff(diff) == [("A", "b.py")]


def test_paths_with_spaces_are_kept():
    # git writes a trailing tab after ---/+++ names that contain a space
    diff = (
        "diff --git a/fixtures/my data.json b/fixtures/my data.json\n"
        "index 1..2 100644\n"
        "--- a/fixtures/my data.json\t\n"
        "+++ b/fixtures/my data.json\t\n"
        "@@ -1 +1 @@\n-{}\n+{\"a\": 1}\n"
        "diff --git a/pkg/leaf.py b/pkg/leaf.py\n"
        "index 1..2 100644\n--- a/pkg/leaf.py\n+++ b/pkg/leaf.py\n@@ -1 +1 @@\n-X = 1\n+X = 2\n"
    )
    assert status_from_unified_diff(diff) == [("M", "fixtures/my data.json"), ("M", "pkg/leaf.py")]


def test_binary_change_with_spaces_uses_the_header():
    diff = (
        "diff --git a/assets/my logo.png b/assets/my logo.png\n"
        "index 1..2 100644\n"
        "Binary files a/assets/my logo.png and b/assets/my logo.png differ\n"
    )
    assert status_from_unified_diff(diff) == [("M", "assets/my logo.png")]


def test_quoted_non_ascii_paths_are_unquoted():
    diff = (
        'diff --git "a/caf\\303\\251.py" "b/caf\\303\\251.py"\n'
        "index 1..2 100644\n"
        '--- "a/caf\\303\\251.py"\n'
        '+++ "b/caf\\303\\251.py"\n'
        "@@ -1 +1 @@\n-X = 1\n+X = 2\n"
    )
    assert status_from_unified_diff(diff) == [("M", "caf\u00e9.py")]


def test_hunk_lines_that_look_like_headers_are_ignored():
    diff = (
        "diff --git a/db/schema.sql b/db/schema.sql\n"
        "index 1..2 100644\n--- a/db/schema.sql\n+++ b/db/schema.sql\n"
        "@@ -1,2 +1,1 @@\n"
        "--- a removed SQL comment\n"
        "+++ an added line that starts with ++\n"
    )
    assert status_from_unified_diff(diff) == [("M", "db/schema.sql")]


def test_unreadable_header_is_kept_so_it_widens():
    diff = "diff --git a/one b/two three\nindex 1..2 100644\n"
    pairs = status_from_unified_diff(diff)
    assert len(pairs) == 1  # never silently dropped


# --- git -------------------------------------------------------------------

def git(cwd, *args):
    subprocess.run(["git", "-c", "user.email=t@t.t", "-c", "user.name=t", *args],
                   cwd=cwd, check=True, capture_output=True)


def test_git_paths_are_relative_to_a_subfolder_root(make_tree):
    repo = make_tree({
        "services/api/pkg/__init__.py": "",
        "services/api/pkg/core.py": "X = 1\n",
        "services/web/my app.js": "x\n",
        "docs/guide.md": "x\n",
    })
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    (repo / "services/api/pkg/core.py").write_text("X = 2\n")
    (repo / "services/web/my app.js").write_text("y\n")
    (repo / "services/api/pkg/new.py").write_text("")  # untracked
    pairs = status_from_git(repo / "services/api", "HEAD")
    assert sorted(pairs) == [
        ("A", "pkg/new.py"),
        ("M", "../web/my app.js"),
        ("M", "pkg/core.py"),
    ]


def test_git_rename_is_a_deletion_plus_an_addition(make_tree):
    repo = make_tree({"a.py": "X = 1\n" * 20})
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    git(repo, "mv", "a.py", "b.py")
    assert sorted(status_from_git(repo, "HEAD")) == [("A", "b.py"), ("D", "a.py")]


def test_git_untracked_files_can_be_left_out(make_tree):
    repo = make_tree({"a.py": ""})
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "init")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_new.py").write_text("")
    assert status_from_git(repo, "HEAD") == [("A", "tests/test_new.py")]
    assert status_from_git(repo, "HEAD", untracked=False) == []


def test_git_errors_carry_git_message(tmp_path):
    with pytest.raises(GitError, match="not a git repository"):
        status_from_git(tmp_path, "HEAD")
