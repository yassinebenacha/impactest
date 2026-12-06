from impactest.diff import files_from_unified_diff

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
    from impactest.diff import status_from_unified_diff
    assert status_from_unified_diff(SAMPLE) == [("M", "pkg/a.py"), ("M", "README.md")]
    new = "diff --git a/x.py b/x.py\nnew file mode 100644\nindex 000..111\n--- /dev/null\n+++ b/x.py\n@@ -0,0 +1 @@\n+A=1\n"
    assert status_from_unified_diff(new) == [("A", "x.py")]
    gone = "diff --git a/y.py b/y.py\ndeleted file mode 100644\nindex 111..000\n--- a/y.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-A=1\n"
    assert status_from_unified_diff(gone) == [("D", "y.py")]
