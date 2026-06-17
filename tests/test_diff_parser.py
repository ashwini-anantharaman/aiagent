import unittest

from drift.diff_parser import parse_unified_diff


SAMPLE_DIFF = """\
diff --git a/api.py b/api.py
index 1111111..2222222 100644
--- a/api.py
+++ b/api.py
@@ -1,6 +1,6 @@
 def get_user():
     return {
-        "user_id": user.user_id,
+        "uid": user.uid,
         "name": user.name,
     }
"""


class DiffParserTests(unittest.TestCase):
    def test_extracts_rename_from_unified_diff(self) -> None:
        parsed = parse_unified_diff(SAMPLE_DIFF)
        self.assertEqual(len(parsed.changes), 1)
        change = parsed.changes[0]
        self.assertEqual(change.old_name, "user_id")
        self.assertEqual(change.new_name, "uid")
        self.assertEqual(change.file_path, "api.py")


if __name__ == "__main__":
    unittest.main()
