#!/usr/bin/env python3
"""Re-run the exact 10 semantic_live.json candidates with contract-surface pre-filter."""

from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from drift.contract_surface import SurfaceVerdict, filter_diff_for_semantic
from drift.detect_renames import detect_field_changes, run_git_diff
from drift.detect_semantic import detect_semantic_drift_detailed

ROOT = Path(__file__).resolve().parent.parent
REPO_DIRS = {
    "posthog": ROOT / "eval/semantic_work/posthog",
    "appwrite": ROOT / "eval/semantic_work/appwrite",
}

# Manual labels from original live eval (same 15 flags)
ORIGINAL_LABELS: dict[tuple[str, str], str] = {
    ("posthog", "30813dc1"): "FP",
    ("posthog", "ea1a4040"): "TP",
    ("posthog", "be8d5af7"): "TP",
    ("posthog", "57f74c7e"): "FP",  # kafka batch — 3 flags, all FP
    ("posthog", "13c0f73b"): "FP",
    ("appwrite", "c38a4994"): "TP",  # mixed — 3 flags
    ("appwrite", "6e581014"): "FP",
    ("appwrite", "a553db94"): "TP",
}


@dataclass
class RerunCase:
    repo: str
    commit: str
    diff_chars: int
    prefilter_removed_files: int
    prefilter_skipped_llm: bool
    skipped_reason: str | None
    surface_summary: list[dict]
    semantic_flags: list[dict]
    above_threshold: int
    below_threshold: int


def _resolve_rev(repo: Path, short: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", short],
        capture_output=True,
        text=True,
        check=True,
    )
    full = proc.stdout.strip()
    parent = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", f"{short}^"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return f"{parent}..{full}"


def _commit_message(repo: Path, short: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%B", short],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip()


def rerun_from_baseline(baseline_path: Path, threshold: float = 0.75) -> dict:
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    cases: list[RerunCase] = []

    for item in baseline["cases"]:
        repo_label = item["repo"]
        short = item["commit"]
        repo = REPO_DIRS[repo_label]
        rev = _resolve_rev(repo, short)
        diff = run_git_diff(repo, rev)
        surface = filter_diff_for_semantic(diff)
        msg = _commit_message(repo, short)
        detailed = detect_semantic_drift_detailed(
            diff, msg, confidence_threshold=threshold, apply_surface_filter=True
        )

        cases.append(
            RerunCase(
                repo=repo_label,
                commit=short,
                diff_chars=len(diff),
                prefilter_removed_files=surface.removed_before_llm,
                prefilter_skipped_llm=not detailed.drifts and detailed.skipped_reason is not None,
                skipped_reason=detailed.skipped_reason,
                surface_summary=[
                    {
                        "path": c.path,
                        "verdict": c.verdict.value,
                        "role": c.role.value,
                        "reasons": c.reasons,
                        "comment_only": c.comment_only,
                        "error_handling_only": c.error_handling_only,
                    }
                    for c in surface.classifications
                ],
                semantic_flags=[asdict(d) for d in detailed.drifts],
                above_threshold=sum(1 for d in detailed.drifts if d.auto_act),
                below_threshold=sum(1 for d in detailed.drifts if not d.auto_act),
            )
        )

    total_flags = sum(len(c.semantic_flags) for c in cases)
    llm_calls = sum(1 for c in cases if not c.prefilter_skipped_llm and c.semantic_flags is not None)
    skipped = sum(1 for c in cases if c.prefilter_skipped_llm)

    return {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "threshold": threshold,
        "baseline": str(baseline_path),
        "candidates_run": len(cases),
        "prefilter_skipped_llm": skipped,
        "llm_calls_made": sum(
            1 for c in cases if c.semantic_flags or (not c.prefilter_skipped_llm)
        ),
        "total_semantic_flags": total_flags,
        "above_threshold": sum(c.above_threshold for c in cases),
        "below_threshold": sum(c.below_threshold for c in cases),
        "cases": [asdict(c) for c in cases],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, default=Path("eval/semantic_live.json"))
    parser.add_argument("--output", type=Path, default=Path("eval/semantic_live_filtered.json"))
    parser.add_argument("--threshold", type=float, default=0.75)
    args = parser.parse_args()

    payload = rerun_from_baseline(args.baseline, threshold=args.threshold)
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({k: payload[k] for k in payload if k != "cases"}, indent=2))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
