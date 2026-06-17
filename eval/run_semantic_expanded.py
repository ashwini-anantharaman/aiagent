#!/usr/bin/env python3
"""Expanded live semantic eval (30–40 commits) with contract-surface pre-filter."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from drift.contract_surface import filter_diff_for_semantic
from drift.detect_renames import detect_field_changes, run_git_diff
from drift.detect_semantic import detect_semantic_drift_detailed

ROOT = Path(__file__).resolve().parent.parent

REPOS = [
    ("posthog", ROOT / "eval/semantic_work/posthog", 20),
    ("appwrite", ROOT / "eval/semantic_work/appwrite", 20),
]


@dataclass
class ExpandedCase:
    repo: str
    commit: str
    diff_chars: int
    prefilter_skipped_llm: bool
    skipped_reason: str | None
    llm_called: bool
    semantic_flags: list[dict]
    above_threshold: int
    below_threshold: int


def _commits(repo: Path, n: int) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", f"--max-count={n}", "--format=%H"],
        capture_output=True,
        text=True,
        check=False,
    )
    return [c for c in proc.stdout.splitlines() if c.strip()]


def _commit_message(repo: Path, commit: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", "-1", "--format=%B", commit],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip()


def collect_candidates(max_total: int = 35) -> list[tuple[str, Path, str, str]]:
    out: list[tuple[str, Path, str, str]] = []
    for label, repo, per_repo in REPOS:
        if not repo.exists():
            continue
        commits = _commits(repo, 250)
        found = 0
        for i, commit in enumerate(commits):
            if i + 1 >= len(commits) or found >= per_repo or len(out) >= max_total:
                break
            parent = commits[i + 1]
            rev = f"{parent}..{commit}"
            try:
                diff = run_git_diff(repo, rev)
            except RuntimeError:
                continue
            if len(diff) < 200:
                continue
            changes = detect_field_changes(diff_text=diff)
            keywords = ("schema", "api", "serialize", "dto", "http/", "/Http/")
            if changes or any(k in diff.lower() for k in keywords):
                out.append((label, repo, rev, _commit_message(repo, commit)))
                found += 1
    return out[:max_total]


def run_expanded(*, max_total: int, threshold: float, output: Path) -> dict:
    if not os.environ.get("OPENAI_API_KEY"):
        return {"error": "OPENAI_API_KEY not set", "candidates_collected": 0}

    cases: list[ExpandedCase] = []
    candidates = collect_candidates(max_total=max_total)

    for label, repo, rev, msg in candidates:
        diff = run_git_diff(repo, rev)
        surface = filter_diff_for_semantic(diff)
        detailed = detect_semantic_drift_detailed(
            diff, msg, confidence_threshold=threshold, apply_surface_filter=True
        )
        llm_called = surface.llm_eligible and (
            detailed.skipped_reason is None
            or detailed.skipped_reason == "LLM returned invalid JSON"
        )

        cases.append(
            ExpandedCase(
                repo=label,
                commit=rev.split("..")[-1][:8],
                diff_chars=len(diff),
                prefilter_skipped_llm=not surface.llm_eligible,
                skipped_reason=detailed.skipped_reason,
                llm_called=llm_called,
                semantic_flags=[asdict(d) for d in detailed.drifts],
                above_threshold=sum(1 for d in detailed.drifts if d.auto_act),
                below_threshold=sum(1 for d in detailed.drifts if not d.auto_act),
            )
        )

    prefilter_skipped = sum(1 for c in cases if c.prefilter_skipped_llm)
    llm_calls = sum(1 for c in cases if c.llm_called)
    total_flags = sum(len(c.semantic_flags) for c in cases)

    payload = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "threshold": threshold,
        "candidates_run": len(cases),
        "prefilter_skipped_llm": prefilter_skipped,
        "llm_calls_made": llm_calls,
        "total_semantic_flags": total_flags,
        "above_threshold": sum(c.above_threshold for c in cases),
        "below_threshold": sum(c.below_threshold for c in cases),
        "repos": [r[0] for r in REPOS],
        "cases": [asdict(c) for c in cases],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-total", type=int, default=35)
    parser.add_argument("--threshold", type=float, default=0.75)
    parser.add_argument("--output", type=Path, default=Path("eval/semantic_expanded.json"))
    args = parser.parse_args()
    result = run_expanded(max_total=args.max_total, threshold=args.threshold, output=args.output)
    summary = {k: result[k] for k in result if k != "cases"}
    print(json.dumps(summary, indent=2))
    if "cases" in result:
        print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
