#!/usr/bin/env python3
"""CLI entrypoint for the cross-repo drift detector."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from drift.detect_renames import detect_renames, run_git_diff
from drift.detect_semantic import detect_semantic_drift
from drift.patch import apply_plan_to_temp, build_patch_plan
from drift.report import build_report, write_report


def _get_commit_message(backend_repo: Path, rev_range: str) -> str:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Detect cross-repo API field drift between backend and frontend."
    )
    parser.add_argument("--backend", type=Path, required=True, help="Backend repo path")
    parser.add_argument("--frontend", type=Path, required=True, help="Frontend repo path")
    parser.add_argument(
        "--diff-file",
        type=Path,
        help="Use a saved git diff instead of running git in backend repo",
    )
    parser.add_argument(
        "--rev-range",
        default="HEAD~1..HEAD",
        help="Git revision range for backend diff (default: HEAD~1..HEAD)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Where to write JSON + markdown reports",
    )
    parser.add_argument(
        "--semantic",
        action="store_true",
        help="Run LLM semantic drift detection (requires OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--semantic-cache",
        type=Path,
        help="Path to cached semantic drift JSON for demos",
    )
    parser.add_argument(
        "--confidence-threshold",
        type=float,
        default=0.75,
        help="Auto-act threshold for semantic drift",
    )
    parser.add_argument(
        "--patch",
        action="store_true",
        help="Build and validate a patch in a temp copy",
    )
    parser.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip validation when patching (still emits diff only)",
    )
    args = parser.parse_args(argv)

    backend = args.backend.resolve()
    frontend = args.frontend.resolve()
    if not backend.is_dir() or not frontend.is_dir():
        print("Backend and frontend paths must be directories.", file=sys.stderr)
        return 2

    diff_text = None
    if args.diff_file:
        diff_text = args.diff_file.read_text(encoding="utf-8")
    else:
        diff_text = run_git_diff(backend, args.rev_range)

    rename_detections = detect_renames(
        backend,
        frontend,
        diff_text=diff_text,
        rev_range=args.rev_range,
    )

    semantic_drifts = []
    if args.semantic or args.semantic_cache:
        commit_msg = _get_commit_message(backend, args.rev_range)
        semantic_drifts = detect_semantic_drift(
            diff_text,
            commit_msg,
            confidence_threshold=args.confidence_threshold,
            cache_path=str(args.semantic_cache) if args.semantic_cache else None,
        )

    patch_plan = None
    patch_result = None
    if args.patch:
        patch_plan = build_patch_plan(rename_detections, frontend)
        if args.no_validate:
            from drift.patch import PatchResult

            patch_result = PatchResult(plan=patch_plan, applied=False)
        else:
            patch_result = apply_plan_to_temp(frontend, patch_plan)

    report = build_report(
        rename_detections,
        semantic_drifts,
        patch_plan=patch_plan,
        patch_result=patch_result,
        backend=str(backend),
        frontend=str(frontend),
        rev_range=args.rev_range,
    )
    json_path, md_path = write_report(report, args.output_dir)
    print(f"Wrote {json_path}")
    print(f"Wrote {md_path}")

    renames_with_consumers = sum(1 for d in rename_detections if d.consumers)
    print(
        f"Detected {len(rename_detections)} field change(s); "
        f"{renames_with_consumers} affect the frontend."
    )
    if semantic_drifts:
        review = sum(1 for s in semantic_drifts if not s.auto_act)
        print(
            f"Semantic drift: {len(semantic_drifts)} flagged, "
            f"{review} below confidence threshold."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
