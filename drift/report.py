"""Layer 4: confidence-ranked report and diff output."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from drift.detect_renames import RenameDetection
from drift.detect_semantic import SemanticDrift
from drift.patch import PatchPlan, PatchResult


@dataclass
class DriftReport:
    generated_at: str
    rename_detections: list[RenameDetection]
    semantic_drifts: list[SemanticDrift]
    patch_plan: PatchPlan | None = None
    patch_result: PatchResult | None = None
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at,
            "rename_detections": [
                {
                    "change": asdict(d.change),
                    "consumers": [asdict(c) for c in d.consumers],
                }
                for d in self.rename_detections
            ],
            "semantic_drifts": [asdict(s) for s in self.semantic_drifts],
            "patch": {
                "combined_diff": self.patch_plan.combined_diff
                if self.patch_plan
                else "",
                "applied": self.patch_result.applied if self.patch_result else False,
                "validation": asdict(self.patch_result.validation)
                if self.patch_result and self.patch_result.validation
                else None,
            },
            "metadata": self.metadata,
        }


def build_report(
    rename_detections: list[RenameDetection],
    semantic_drifts: list[SemanticDrift],
    patch_plan: PatchPlan | None = None,
    patch_result: PatchResult | None = None,
    **metadata: str,
) -> DriftReport:
    return DriftReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        rename_detections=rename_detections,
        semantic_drifts=sorted(
            semantic_drifts, key=lambda s: s.confidence, reverse=True
        ),
        patch_plan=patch_plan,
        patch_result=patch_result,
        metadata=metadata,
    )


def render_markdown(report: DriftReport) -> str:
    lines = [
        "# Cross-Repo Drift Report",
        "",
        f"Generated: {report.generated_at}",
        "",
        "## Deterministic renames (Layer 1)",
        "",
    ]
    if not report.rename_detections:
        lines.append("_No field renames/removals detected._")
    else:
        for det in report.rename_detections:
            ch = det.change
            target = ch.new_name or "(removed)"
            lines.append(f"- `{ch.old_name}` → `{target}` in `{ch.file_path}`")
            if det.consumers:
                lines.append("  - Frontend consumers:")
                for c in det.consumers:
                    lines.append(
                        f"    - `{c.file_path}:{c.line_number}` — `{c.line_text.strip()}`"
                    )
            else:
                lines.append("  - _No frontend consumers found._")
    lines.extend(["", "## Semantic drift (Layer 2)", ""])
    if not report.semantic_drifts:
        lines.append("_No semantic drift flagged (or LLM unavailable)._")
    else:
        for drift in report.semantic_drifts:
            flag = "AUTO" if drift.auto_act else "REVIEW"
            lines.append(
                f"- [{flag}] ({drift.confidence:.2f}) **{drift.change_type}**: "
                f"{drift.description}"
            )
            if drift.affected_fields:
                lines.append(f"  - Fields: {', '.join(drift.affected_fields)}")
            if drift.evidence:
                lines.append(f"  - Evidence: {drift.evidence}")
    lines.extend(["", "## Proposed patch (Layer 3)", ""])
    if report.patch_plan and report.patch_plan.combined_diff.strip():
        lines.append("```diff")
        lines.append(report.patch_plan.combined_diff.rstrip())
        lines.append("```")
        if report.patch_result:
            lines.append(
                f"\nValidation: **{report.patch_result.validation.summary}** "
                f"(applied={report.patch_result.applied})"
            )
    else:
        lines.append("_No patch generated._")
    return "\n".join(lines) + "\n"


def write_report(
    report: DriftReport,
    output_dir: Path,
    *,
    basename: str = "drift_report",
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{basename}.json"
    md_path = output_dir / f"{basename}.md"
    json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
