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
