"""Shared scan orchestration for CLI and web API."""

from __future__ import annotations

import subprocess
from dataclasses import asdict
from pathlib import Path

from drift.contract_surface import filter_diff_for_semantic
from drift.detect_renames import detect_renames, run_git_diff
from drift.detect_semantic import detect_semantic_drift_detailed
from drift.patch import PatchResult, apply_plan_to_temp, build_patch_plan
from drift.report import DriftReport, build_report


def _commit_message(backend_repo: Path, rev_range: str) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(backend_repo), "log", "-1", "--format=%B", rev_range.split("..")[-1]],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.stdout.strip()
    except Exception:
        return ""


def run_scan(
    backend: Path,
    frontend: Path,
    *,
    diff_file: Path | None = None,
    rev_range: str = "HEAD~1..HEAD",
    semantic: bool = False,
    semantic_cache: Path | None = None,
    confidence_threshold: float = 0.75,
    patch: bool = False,
    validate: bool = True,
    apply_surface_filter: bool = True,
) -> DriftReport:
    backend = backend.resolve()
    frontend = frontend.resolve()
    if not backend.is_dir() or not frontend.is_dir():
        raise ValueError("Backend and frontend paths must be existing directories")

    diff_text = diff_file.read_text(encoding="utf-8") if diff_file else run_git_diff(backend, rev_range)

    rename_detections = detect_renames(
        backend, frontend, diff_text=diff_text, rev_range=rev_range
    )

    semantic_drifts = []
    surface_summary = None
    semantic_meta: dict = {}

    if semantic or semantic_cache:
        commit_msg = _commit_message(backend, rev_range)
        if semantic_cache and semantic_cache.exists():
            from drift.detect_semantic import detect_semantic_drift

            semantic_drifts = detect_semantic_drift(
                diff_text,
                commit_msg,
                confidence_threshold=confidence_threshold,
                cache_path=str(semantic_cache),
            )
            semantic_meta["source"] = "cache"
        else:
            detailed = detect_semantic_drift_detailed(
                diff_text,
                commit_msg,
                confidence_threshold=confidence_threshold,
                apply_surface_filter=apply_surface_filter,
            )
            semantic_drifts = detailed.drifts
            semantic_meta["skipped_reason"] = detailed.skipped_reason
            semantic_meta["source"] = "live"
            if detailed.surface_filter:
                surface = detailed.surface_filter
                surface_summary = [
                    {
                        "path": c.path,
                        "verdict": c.verdict.value,
                        "role": c.role.value,
                        "reasons": c.reasons,
                    }
                    for c in surface.classifications
                ]
                semantic_meta["llm_eligible"] = surface.llm_eligible
                semantic_meta["prefilter_removed"] = surface.removed_before_llm
    else:
        if apply_surface_filter:
            surface = filter_diff_for_semantic(diff_text)
            surface_summary = [
                {
                    "path": c.path,
                    "verdict": c.verdict.value,
                    "role": c.role.value,
                    "reasons": c.reasons,
                }
                for c in surface.classifications
            ]
            semantic_meta["llm_eligible"] = surface.llm_eligible
            semantic_meta["prefilter_removed"] = surface.removed_before_llm

    patch_plan = None
    patch_result = None
    if patch:
        patch_plan = build_patch_plan(rename_detections, frontend)
        if validate:
            patch_result = apply_plan_to_temp(frontend, patch_plan)
        else:
            patch_result = PatchResult(plan=patch_plan, applied=False)

    report = build_report(
        rename_detections,
        semantic_drifts,
        patch_plan=patch_plan,
        patch_result=patch_result,
        backend=str(backend),
        frontend=str(frontend),
        rev_range=rev_range,
        **semantic_meta,
    )
    if surface_summary is not None:
        report.metadata["surface_summary"] = surface_summary
    return report


def report_to_api_dict(report: DriftReport) -> dict:
    data = report.to_dict()
    data["summary"] = {
        "field_changes": len(report.rename_detections),
        "frontend_breakages": sum(1 for d in report.rename_detections if d.consumers),
        "semantic_flags": len(report.semantic_drifts),
        "semantic_auto_act": sum(1 for s in report.semantic_drifts if s.auto_act),
        "patch_applied": report.patch_result.applied if report.patch_result else False,
        "validation_passed": (
            report.patch_result.validation.passed
            if report.patch_result and report.patch_result.validation
            else None
        ),
    }
    return data
