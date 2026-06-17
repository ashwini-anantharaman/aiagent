"""Layer 3: build reviewable diffs, apply to temp copy, validate, rollback."""

from __future__ import annotations

import difflib
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from drift.detect_renames import ConsumerMatch, RenameDetection
from drift.validate import ValidationCommand, ValidationResult, validate_repo


@dataclass
class FilePatch:
    file_path: str
    old_text: str
    new_text: str
    unified_diff: str


@dataclass
class PatchPlan:
    patches: list[FilePatch] = field(default_factory=list)

    @property
    def combined_diff(self) -> str:
        return "\n".join(p.unified_diff for p in self.patches if p.unified_diff.strip())


@dataclass
class PatchResult:
    plan: PatchPlan
    validation: ValidationResult | None = None
    applied: bool = False
    temp_dir: str | None = None


def _replace_field_in_line(line: str, old_name: str, new_name: str) -> str:
    return re.sub(rf"\b{re.escape(old_name)}\b", new_name, line)


def build_patch_plan(
    detections: list[RenameDetection],
    frontend_root: Path,
) -> PatchPlan:
    """Generate unified diffs for deterministic rename fixes."""
    plan = PatchPlan()
    # file -> list of (old_name, new_name) renames to apply
    file_renames: dict[str, list[tuple[str, str]]] = {}

    for detection in detections:
        change = detection.change
        if not change.new_name or not detection.consumers:
            continue
        for consumer in detection.consumers:
            file_renames.setdefault(consumer.file_path, []).append(
                (change.old_name, change.new_name)
            )

    for file_path, renames in file_renames.items():
        abs_path = frontend_root / file_path
        if not abs_path.exists():
            continue
        original = abs_path.read_text(encoding="utf-8")
        updated = original
        for old_name, new_name in renames:
            updated = re.sub(rf"\b{re.escape(old_name)}\b", new_name, updated)
        if updated == original:
            continue
        diff = "".join(
            difflib.unified_diff(
                original.splitlines(keepends=True),
                updated.splitlines(keepends=True),
                fromfile=f"a/{file_path}",
                tofile=f"b/{file_path}",
            )
        )
        plan.patches.append(
            FilePatch(
                file_path=file_path,
                old_text=original,
                new_text=updated,
                unified_diff=diff,
            )
        )
    return plan


def apply_plan_to_temp(
    frontend_root: Path,
    plan: PatchPlan,
    validation_commands: list[ValidationCommand] | None = None,
) -> PatchResult:
    """Copy frontend to a temp dir, apply patches, validate, rollback on failure."""
    temp_dir = tempfile.mkdtemp(prefix="drift-patch-")
    dest = Path(temp_dir) / "frontend"
    shutil.copytree(frontend_root, dest)

    for patch in plan.patches:
        target = dest / patch.file_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(patch.new_text, encoding="utf-8")

    if validation_commands is None:
        validation = validate_repo(dest)
    else:
        resolved = [
            ValidationCommand(
                name=cmd.name,
                cmd=cmd.cmd,
                cwd=cmd.cwd or dest,
            )
            for cmd in validation_commands
        ]
        validation = validate_repo(dest, resolved)
    applied = validation.passed

    if not applied:
        shutil.rmtree(temp_dir, ignore_errors=True)
        return PatchResult(
            plan=plan,
            validation=validation,
            applied=False,
            temp_dir=None,
        )

    return PatchResult(
        plan=plan,
        validation=validation,
        applied=True,
        temp_dir=temp_dir,
    )


def apply_single_consumer_patch(
    frontend_root: Path,
    consumer: ConsumerMatch,
    old_name: str,
    new_name: str,
) -> FilePatch | None:
    abs_path = frontend_root / consumer.file_path
    if not abs_path.exists():
        return None
    original = abs_path.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    idx = consumer.line_number - 1
    if not (0 <= idx < len(lines)):
        return None
    lines[idx] = _replace_field_in_line(lines[idx], old_name, new_name)
    updated = "".join(lines)
    if updated == original:
        return None
    diff = "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{consumer.file_path}",
            tofile=f"b/{consumer.file_path}",
        )
    )
    return FilePatch(
        file_path=consumer.file_path,
        old_text=original,
        new_text=updated,
        unified_diff=diff,
    )
