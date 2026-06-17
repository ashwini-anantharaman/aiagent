#!/usr/bin/env python3
"""Rigorous eval: score rename detection with TP/FP/FN against ground truth."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from drift.detect_renames import detect_field_changes, detect_renames, locate_consumers, run_git_diff

# Files likely to contain API/schema field definitions
API_PATH_HINTS = re.compile(
    r"(api|schema|model|serializ|dto|types?|openapi|swagger|proto|graphql|"
    r"resource|controller|serializer|entity|contract)",
    re.I,
)


@dataclass
class RenameEvent:
    repo_label: str
    commit: str
    file_path: str
    old_name: str
    new_name: str | None
    frontend_uses_old: bool
    detector_found_consumer: bool
    consumer_count: int


@dataclass
class EvalReport:
    started_at: str
    repo_pairs: list[str] = field(default_factory=list)
    events: list[RenameEvent] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def compute_metrics(self) -> None:
        # Ground-truth drift: backend renamed/removed field AND frontend still references old name
        drift_cases = [e for e in self.events if e.frontend_uses_old]
        tp = [e for e in drift_cases if e.detector_found_consumer]
        fn = [e for e in drift_cases if not e.detector_found_consumer]

        # Detections where frontend does NOT use old name (detector flagged consumers wrongly)
        fp_candidates = [e for e in self.events if e.detector_found_consumer and not e.frontend_uses_old]

        # Backend field changes with no frontend impact (expected non-issues)
        no_drift = [e for e in self.events if not e.frontend_uses_old and not e.detector_found_consumer]

        precision = len(tp) / (len(tp) + len(fp_candidates)) if (tp or fp_candidates) else None
        recall = len(tp) / (len(tp) + len(fn)) if (tp or fn) else None

        self.metrics = {
            "commits_scanned": len({(e.repo_label, e.commit) for e in self.events}),
            "field_change_events": len(self.events),
            "ground_truth_drift_cases": len(drift_cases),
            "true_positives": len(tp),
            "false_negatives": len(fn),
            "false_positives": len(fp_candidates),
            "true_negatives_no_action_needed": len(no_drift),
            "rename_precision": round(precision, 3) if precision is not None else None,
            "rename_recall": round(recall, 3) if recall is not None else None,
            "detector_consumer_flags_total": sum(1 for e in self.events if e.detector_found_consumer),
        }


def _parse_repo_line(line: str) -> tuple[str, str, str] | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = [p.strip() for p in line.split("|")]
    if len(parts) == 2:
        return parts[0], parts[1], parts[0].split("/")[-1]
    if len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    return None


def _resolve_repo(spec: str, root: Path, work_dir: Path, kind: str, label: str) -> Path:
    for candidate in (Path(spec), root / spec):
        if candidate.exists():
            return candidate.resolve()
    dest = work_dir / kind / label.replace("/", "_")
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "200", spec, str(dest)],
        check=True,
        capture_output=True,
    )
    return dest


def _list_commits(repo: Path, max_commits: int) -> list[str]:
    proc = subprocess.run(
        ["git", "-C", str(repo), "log", f"--max-count={max_commits}", "--format=%H"],
        capture_output=True,
        text=True,
        check=False,
    )
    return [c for c in proc.stdout.splitlines() if c.strip()]


def _diff_touches_api(diff_text: str) -> bool:
    for line in diff_text.splitlines():
        if line.startswith("+++ b/") or line.startswith("--- a/"):
            path = line.split("\t")[0].split(" ", 1)[-1]
            if API_PATH_HINTS.search(path):
                return True
    return bool(detect_field_changes(diff_text=diff_text))


def _frontend_uses_field(frontend: Path, field_name: str) -> bool:
    return len(locate_consumers(frontend, field_name, use_ast=False)) > 0


def run_rigorous_eval(
    repos_file: Path,
    work_dir: Path,
    *,
    max_commits: int = 30,
    max_pairs: int | None = None,
) -> EvalReport:
    from drift.diff_parser import parse_unified_diff

    report = EvalReport(started_at=datetime.now(timezone.utc).isoformat())
    root = repos_file.resolve().parent.parent
    pairs_parsed = 0

    for line in repos_file.read_text(encoding="utf-8").splitlines():
        parsed = _parse_repo_line(line)
        if not parsed:
            continue
        if max_pairs and pairs_parsed >= max_pairs:
            break
        backend_spec, frontend_spec, label = parsed
        pairs_parsed += 1
        report.repo_pairs.append(label)

        try:
            backend = _resolve_repo(backend_spec, root, work_dir, "backend", label)
            frontend = _resolve_repo(frontend_spec, root, work_dir, "frontend", label)
        except subprocess.CalledProcessError as exc:
            report.errors.append({"label": label, "error": exc.stderr.decode() if exc.stderr else str(exc)})
            continue

        commits = _list_commits(backend, max_commits)
        for i, commit in enumerate(commits):
            if i + 1 >= len(commits):
                break
            parent = commits[i + 1]
            rev = f"{parent}..{commit}"
            try:
                diff_text = run_git_diff(backend, rev)
            except RuntimeError:
                continue
            if not diff_text.strip():
                continue

            changes = detect_field_changes(diff_text=diff_text)
            if not changes:
                continue

            detections = detect_renames(backend, frontend, diff_text=diff_text, rev_range=rev)
            det_by_old = {d.change.old_name: d for d in detections}

            for change in changes:
                uses_old = _frontend_uses_field(frontend, change.old_name)
                det = det_by_old.get(change.old_name)
                consumers = det.consumers if det else []
                report.events.append(
                    RenameEvent(
                        repo_label=label,
                        commit=commit[:8],
                        file_path=change.file_path,
                        old_name=change.old_name,
                        new_name=change.new_name,
                        frontend_uses_old=uses_old,
                        detector_found_consumer=len(consumers) > 0,
                        consumer_count=len(consumers),
                    )
                )

    report.compute_metrics()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rigorous drift detector eval with TP/FP/FN.")
    parser.add_argument("--repos", type=Path, default=Path(__file__).parent / "repos.txt")
    parser.add_argument("--work-dir", type=Path, default=Path("eval/work"))
    parser.add_argument("--output", type=Path, default=Path("eval/metrics.json"))
    parser.add_argument("--max-commits", type=int, default=30)
    parser.add_argument("--max-pairs", type=int, default=None)
    args = parser.parse_args(argv)

    report = run_rigorous_eval(
        args.repos, args.work_dir, max_commits=args.max_commits, max_pairs=args.max_pairs
    )
    payload = {
        "started_at": report.started_at,
        "repo_pairs": report.repo_pairs,
        "metrics": report.metrics,
        "events": [asdict(e) for e in report.events],
        "errors": report.errors,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(report.metrics, indent=2))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
