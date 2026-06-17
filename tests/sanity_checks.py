"""Part 1 sanity checks — prove detector is generic, not fixture-fitted."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from drift.detect_renames import detect_field_changes, detect_renames, locate_consumers
from drift.diff_parser import parse_unified_diff
from drift.patch import FilePatch, PatchPlan, apply_plan_to_temp
from drift.validate import ValidationCommand, ValidationResult, validate_repo

ROOT = Path(__file__).resolve().parent.parent


class NoDriftSanity(unittest.TestCase):
    def test_no_drift_reports_zero_breakages(self) -> None:
        backend = ROOT / "fixtures/no_drift_backend"
        frontend = ROOT / "fixtures/no_drift_frontend"
        # Init git if needed: one commit, no changes between HEAD~1 and HEAD
        if not (backend / ".git").exists():
            self._init_repo(backend, "Stable API")
        if not (frontend / ".git").exists():
            self._init_repo(frontend, "Matching frontend")

        detections = detect_renames(backend, frontend, rev_range="HEAD~1..HEAD")
        with_consumers = [d for d in detections if d.consumers]
        self.assertEqual(
            with_consumers,
            [],
            f"Expected zero frontend breakages, got: {with_consumers}",
        )

    def _init_repo(self, path: Path, message: str) -> None:
        subprocess.run(["git", "init", "-q"], cwd=path, check=True)
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"], cwd=path, check=True
        )
        subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
        subprocess.run(["git", "add", "."], cwd=path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", message], cwd=path, check=True)


class RollbackSanity(unittest.TestCase):
    def test_bad_patch_fails_validation_and_rolls_back(self) -> None:
        frontend = ROOT / "fixtures/frontend"
        original = (frontend / "ProfileCard.js").read_text(encoding="utf-8")
        broken = "throw new Error('intentional bad patch');\n" + original

        plan = PatchPlan(
            patches=[
                FilePatch(
                    file_path="ProfileCard.js",
                    old_text=original,
                    new_text=broken,
                    unified_diff="(intentionally broken)",
                )
            ]
        )

        result = apply_plan_to_temp(frontend, plan, validation_commands=None)
        self.assertFalse(result.applied, "Broken patch must not be applied")
        self.assertIsNone(result.temp_dir, "Temp dir must be removed on rollback")
        self.assertIsNotNone(result.validation)
        assert result.validation is not None
        self.assertFalse(result.validation.passed)
        failed = [r for r in result.validation.results if not r.get("passed")]
        self.assertTrue(failed, f"Expected failed checks, got: {result.validation.results}")

    def test_validate_catches_runtime_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "broken.js").write_text(
                "throw new Error('broken');\nmodule.exports = {};\n", encoding="utf-8"
            )
            (repo / "package.json").write_text(
                '{"scripts":{"test":"node broken.js"}}', encoding="utf-8"
            )
            result = validate_repo(repo)
            self.assertFalse(result.passed)


class GenericRenameSanity(unittest.TestCase):
    def test_created_at_rename_from_diff_not_hardcoded(self) -> None:
        diff_path = ROOT / "fixtures/diffs/created_at_rename.diff"
        diff_text = diff_path.read_text(encoding="utf-8")
        changes = parse_unified_diff(diff_text).changes
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].old_name, "created_at")
        self.assertEqual(changes[0].new_name, "createdAt")

    def test_locates_created_at_consumer(self) -> None:
        diff_path = ROOT / "fixtures/diffs/created_at_rename.diff"
        frontend = ROOT / "fixtures/second_rename_frontend"
        changes = detect_field_changes(diff_text=diff_path.read_text(encoding="utf-8"))
        consumers = locate_consumers(frontend, changes[0].old_name)
        self.assertEqual(len(consumers), 1)
        self.assertIn("created_at", consumers[0].line_text)


if __name__ == "__main__":
    raise SystemExit(unittest.main(verbosity=2))
