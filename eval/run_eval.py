#!/usr/bin/env python3
"""Eval harness: walk real repo history and score drift detection."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from drift.detect_renames import detect_field_changes, detect_renames, run_git_diff
from drift.detect_semantic import detect_semantic_drift


@dataclass
class EvalCase:
    backend_repo: str
    frontend_repo: str
    rev_range: str
    field_changes: int = 0
    frontend_hits: int = 0
    semantic_flags: int = 0
    error: str | None = None


@dataclass
class EvalMetrics:
    started_at: str
    cases: list[EvalCase] = field(default_factory=list)
    totals: dict = field(default_factory=dict)

    def finalize(self) -> None:
        ok = [c for c in self.cases if not c.error]
        self.totals = {
            "repos_scanned": len(self.cases),
            "successful": len(ok),
            "field_changes": sum(c.field_changes for c in ok),
            "frontend_hits": sum(c.frontend_hits for c in ok),
            "semantic_flags": sum(c.semantic_flags for c in ok),
            "errors": sum(1 for c in self.cases if c.error),
        }


def _load_state(path: Path) -> set[str]:
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return set(data.get("completed", []))


def _save_state(path: Path, completed: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"completed": sorted(completed)}, indent=2),
        encoding="utf-8",
    )


def _resolve_repo(spec: str, root: Path) -> Path:
    candidate = Path(spec)
    if candidate.exists():
        return candidate.resolve()
    rooted = (root / spec).resolve()
    if rooted.exists():
        return rooted
    return candidate


def _clone_if_needed(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "--depth", "50", url, str(dest)],
        check=True,
        capture_output=True,
    )
    return dest


def _parse_repo_line(line: str) -> tuple[str, str, str] | None:
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    parts = [p.strip() for p in line.split("|")]
    if len(parts) == 2:
        return parts[0], parts[1], ""
    if len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    return None


def run_eval(
    repos_file: Path,
    work_dir: Path,
    *,
    state_path: Path | None = None,
    semantic: bool = False,
    max_commits: int = 5,
) -> EvalMetrics:
    metrics = EvalMetrics(started_at=datetime.now(timezone.utc).isoformat())
    completed = _load_state(state_path) if state_path else set()

    for line in repos_file.read_text(encoding="utf-8").splitlines():
        parsed = _parse_repo_line(line)
        if not parsed:
            continue
        backend_spec, frontend_spec, label = parsed
        case_id = label or f"{backend_spec}::{frontend_spec}"
        if case_id in completed:
            continue

        case = EvalCase(
            backend_repo=backend_spec,
            frontend_repo=frontend_spec,
            rev_range="",
        )
        try:
            project_root = repos_file.resolve().parent.parent
            backend = _resolve_repo(backend_spec, project_root)
            if not backend.exists():
                backend = _clone_if_needed(
                    backend_spec, work_dir / "backend" / case_id.replace("/", "_")
                )
            frontend = _resolve_repo(frontend_spec, project_root)
            if not frontend.exists():
                frontend = _clone_if_needed(
                    frontend_spec, work_dir / "frontend" / case_id.replace("/", "_")
                )

            for i in range(1, max_commits + 1):
                rev = f"HEAD~{i}..HEAD~{i - 1}" if i > 1 else "HEAD~1..HEAD"
                case.rev_range = rev
                try:
                    diff_text = run_git_diff(backend, rev)
                except RuntimeError:
                    continue
                if not diff_text.strip():
                    continue

                changes = detect_field_changes(diff_text=diff_text)
                detections = detect_renames(backend, frontend, diff_text=diff_text, rev_range=rev)
                case.field_changes += len(changes)
                case.frontend_hits += sum(1 for d in detections if d.consumers)

                if semantic:
                    proc = subprocess.run(
                        ["git", "-C", str(backend), "log", "-1", "--format=%B", rev.split("..")[-1]],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    drifts = detect_semantic_drift(diff_text, proc.stdout.strip())
                    case.semantic_flags += len(drifts)

            completed.add(case_id)
            if state_path:
                _save_state(state_path, completed)
        except Exception as exc:
            case.error = str(exc)

        metrics.cases.append(case)

    metrics.finalize()
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate drift detector on real repos.")
    parser.add_argument(
        "--repos",
        type=Path,
        default=Path(__file__).parent / "repos.txt",
        help="repos.txt entries: backend_url|frontend_url|label",
    )
    parser.add_argument("--work-dir", type=Path, default=Path("eval/work"))
    parser.add_argument("--state", type=Path, default=Path("eval/state.json"))
    parser.add_argument("--output", type=Path, default=Path("eval/metrics.json"))
    parser.add_argument("--semantic", action="store_true")
    parser.add_argument("--max-commits", type=int, default=5)
    args = parser.parse_args(argv)

    metrics = run_eval(
        args.repos,
        args.work_dir,
        state_path=args.state,
        semantic=args.semantic,
        max_commits=args.max_commits,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "started_at": metrics.started_at,
        "totals": metrics.totals,
        "cases": [asdict(c) for c in metrics.cases],
    }
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps(metrics.totals, indent=2))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
