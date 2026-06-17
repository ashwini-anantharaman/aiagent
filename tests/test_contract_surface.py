"""Tests for contract-surface pre-filter."""

import unittest
from pathlib import Path

from drift.contract_surface import (
    ContractSurfaceConfig,
    SurfaceVerdict,
    classify_file,
    filter_diff_for_semantic,
)
from drift.detect_renames import run_git_diff

ROOT = Path(__file__).resolve().parent.parent
POSTHOG = ROOT / "eval/semantic_work/posthog"


class ContractSurfaceTests(unittest.TestCase):
    def test_hogql_error_handling_excluded_principally(self) -> None:
        if not POSTHOG.exists():
            self.skipTest("posthog clone missing")
        diff = run_git_diff(POSTHOG, "30813dc1^..30813dc1")
        result = filter_diff_for_semantic(diff)
        paths = {c.path: c for c in result.classifications}
        self.assertIn("posthog/hogql/database/database.py", paths)
        db = paths["posthog/hogql/database/database.py"]
        self.assertEqual(db.verdict, SurfaceVerdict.EXCLUDE)
        self.assertFalse(result.llm_eligible)
        self.assertTrue(
            any("not on contract surface" in r for r in db.reasons)
            or db.error_handling_only,
            db.reasons,
        )

    def test_react_frontend_out_of_scope(self) -> None:
        if not POSTHOG.exists():
            self.skipTest("posthog clone missing")
        diff = run_git_diff(POSTHOG, "13c0f73b^..13c0f73b")
        result = filter_diff_for_semantic(diff)
        for clf in result.classifications:
            if clf.path.endswith(".tsx"):
                self.assertEqual(clf.verdict, SurfaceVerdict.OUT_OF_SCOPE)
                self.assertIn("consumer-side", clf.reasons[0])
        self.assertFalse(result.llm_eligible)

    def test_appwrite_http_handler_included(self) -> None:
        appwrite = ROOT / "eval/semantic_work/appwrite"
        if not appwrite.exists():
            self.skipTest("appwrite clone missing")
        diff = run_git_diff(appwrite, "a553db94^..a553db94")
        result = filter_diff_for_semantic(diff)
        included = [c.path for c in result.classifications if c.verdict == SurfaceVerdict.INCLUDE]
        self.assertTrue(
            any("Http/Functions/Update.php" in p for p in included),
            included,
        )


if __name__ == "__main__":
    unittest.main()
