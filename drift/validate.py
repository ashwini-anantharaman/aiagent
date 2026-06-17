"""Validation layer: run typecheck / linter / tests on a repo copy."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ValidationCommand:
    name: str
    cmd: list[str]
    cwd: Path | None = None


@dataclass
class ValidationResult:
    passed: bool
    results: list[dict[str, str | int | bool]] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.passed:
            return "all checks passed"
        failed = [r["name"] for r in self.results if not r.get("passed")]
        return f"failed: {', '.join(failed)}"


def _run_command(command: ValidationCommand) -> dict[str, str | int | bool]:
    cwd = command.cwd
    try:
        proc = subprocess.run(
            command.cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=False,
        )
        return {
            "name": command.name,
            "passed": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-4000:],
        }
    except FileNotFoundError as exc:
        return {
            "name": command.name,
            "passed": False,
            "returncode": -1,
            "stdout": "",
            "stderr": str(exc),
        }


def default_commands(repo_path: Path) -> list[ValidationCommand]:
    """Infer reasonable validation commands from repo contents."""
    commands: list[ValidationCommand] = []
    pkg = repo_path / "package.json"
    if pkg.exists():
        commands.append(
            ValidationCommand(
                name="npm test --if-present",
                cmd=["npm", "test", "--if-present"],
                cwd=repo_path,
            )
        )
        if (repo_path / "tsconfig.json").exists():
            commands.append(
                ValidationCommand(
                    name="tsc --noEmit",
                    cmd=["npx", "tsc", "--noEmit"],
                    cwd=repo_path,
                )
            )
    if (repo_path / "pyproject.toml").exists() or (
        repo_path / "requirements.txt"
    ).exists():
        commands.append(
            ValidationCommand(
                name="python -m compileall",
                cmd=["python3", "-m", "compileall", "-q", "."],
                cwd=repo_path,
            )
        )
    return commands


def validate_repo(
    repo_path: Path,
    commands: list[ValidationCommand] | None = None,
) -> ValidationResult:
    cmds = commands if commands is not None else default_commands(repo_path)
    if not cmds:
        return ValidationResult(
            passed=True,
            results=[{"name": "noop", "passed": True, "stdout": "no checks configured"}],
        )
    results = [_run_command(cmd) for cmd in cmds]
    passed = all(bool(r["passed"]) for r in results)
    return ValidationResult(passed=passed, results=results)
