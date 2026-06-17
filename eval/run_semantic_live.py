#!/usr/bin/env python3
"""Live semantic drift eval on real backend diffs (no cache)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from drift.detect_renames import detect_field_changes, run_git_diff
from drift.detect_semantic import detect_semantic_drift


@dataclass
class SemanticEvalCase:
    repo: str
    commit: str
    diff_chars: int
    rename_fields: list[str]
    semantic_flags: list[dict]
    above_threshold: int
    below_threshold: int


def _clone(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "clone", "--depth", "200", url, str(dest)], check=True, capture_output=True)
    return dest


def _commits(repo: Path, n: int) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", f"--max-count={n}", "--format=%H"],
        capture_output=True,
        text=True,
        check=False,
    )
    return [c for c in proc.stdout.splitlines() if c]


def collect_candidates(work_dir: Path, max_per_repo: int = 5) -> list[tuple[str, Path, str, str]]:
    repos = [
        ("posthog", "https://github.com/PostHog/posthog.git"),
        ("appwrite", "https://github.com/appwrite/appwrite.git"),
        ("medusa", "https://github.com/medusajs/medusa.git"),
        ("parse", "https://github.com/parse-community/parse-server.git"),
        ("pocketbase", "https://github.com/pocketbase/pocketbase.git"),
    ]
    out: list[tuple[str, Path, str, str]] = []
    for label, url in repos:
        repo = _clone(url, work_dir / label)
        commits = _commits(repo, 80)
        found = 0
        for i, commit in enumerate(commits):
            if i + 1 >= len(commits) or found >= max_per_repo:
                break
            parent = commits[i + 1]
            rev = f"{parent}..{commit}"
            try:
                diff = run_git_diff(repo, rev)
            except RuntimeError:
                continue
            if len(diff) < 200:
                continue
            # Prefer diffs with field-key changes OR substantive API edits
            changes = detect_field_changes(diff_text=diff)
            if changes or any(k in diff.lower() for k in ("schema", "api", "serialize", "dto")):
                proc = subprocess.run(
                    ["git", "-C", str(repo), "log", "-1", "--format=%B", commit],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                out.append((label, repo, rev, proc.stdout.strip()))
                found += 1
                if len(out) >= 10:
                    return out
    return out


def run_semantic_eval(
    *,
    work_dir: Path,
    threshold: float = 0.75,
    output: Path,
) -> dict:
    if not os.environ.get("OPENAI_API_KEY"):
        return {
            "error": "OPENAI_API_KEY not set — live semantic eval could not run",
            "candidates_collected": 0,
        }

    cases: list[SemanticEvalCase] = []
    candidates = collect_candidates(work_dir)

    for label, repo, rev, commit_msg in candidates:
        diff = run_git_diff(repo, rev)
        renames = detect_field_changes(diff_text=diff)
        drifts = detect_semantic_drift(
            diff,
            commit_msg,
            confidence_threshold=threshold,
            cache_path=None,
        )
        cases.append(
            SemanticEvalCase(
                repo=label,
                commit=rev.split("..")[-1][:8],
                diff_chars=len(diff),
                rename_fields=[c.old_name for c in renames],
                semantic_flags=[asdict(d) for d in drifts],
                above_threshold=sum(1 for d in drifts if d.auto_act),
                below_threshold=sum(1 for d in drifts if not d.auto_act),
            )
        )

    total_flags = sum(len(c.semantic_flags) for c in cases)
    above = sum(c.above_threshold for c in cases)
    below = sum(c.below_threshold for c in cases)

    payload = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "threshold": threshold,
        "candidates_run": len(cases),
        "total_semantic_flags": total_flags,
        "above_threshold": above,
        "below_threshold": below,
        "cases": [asdict(c) for c in cases],
        "note": (
            "False-positive rate requires manual labeling of each flag. "
            "Automated FP count is NOT inferred here."
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work-dir", type=Path, default=Path("eval/semantic_work"))
    parser.add_argument("--output", type=Path, default=Path("eval/semantic_live.json"))
    parser.add_argument("--threshold", type=float, default=0.75)
    args = parser.parse_args()
    result = run_semantic_eval(work_dir=args.work_dir, threshold=args.threshold, output=args.output)
    print(json.dumps({k: result[k] for k in result if k != "cases"}, indent=2))
    if "cases" in result:
        print(f"Wrote {args.output} ({len(result['cases'])} cases)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
