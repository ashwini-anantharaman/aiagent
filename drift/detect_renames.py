"""Layer 1: deterministic rename/removal detection (no LLM)."""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from drift.diff_parser import FieldChange, parse_unified_diff


@dataclass
class ConsumerMatch:
    file_path: str
    line_number: int
    line_text: str
    field_name: str
    match_kind: str  # "grep" | "ast"


@dataclass
class RenameDetection:
    change: FieldChange
    consumers: list[ConsumerMatch] = field(default_factory=list)


def run_git_diff(repo_path: Path, rev_range: str = "HEAD~1..HEAD") -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_path), "diff", rev_range],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"git diff failed in {repo_path}: {result.stderr.strip()}"
        )
    return result.stdout


def detect_field_changes(
    diff_text: str | None = None,
    *,
    backend_repo: Path | None = None,
    rev_range: str = "HEAD~1..HEAD",
) -> list[FieldChange]:
    if diff_text is None:
        if backend_repo is None:
            raise ValueError("Provide diff_text or backend_repo")
        diff_text = run_git_diff(backend_repo, rev_range)
    return parse_unified_diff(diff_text).changes


def _grep_consumers(
    frontend_root: Path,
    field_name: str,
    extensions: tuple[str, ...] = (".js", ".jsx", ".ts", ".tsx", ".py", ".vue"),
) -> list[ConsumerMatch]:
    pattern = re.compile(rf"\b{re.escape(field_name)}\b")
    matches: list[ConsumerMatch] = []

    for path in frontend_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix not in extensions:
            continue
        if "node_modules" in path.parts or ".git" in path.parts:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                matches.append(
                    ConsumerMatch(
                        file_path=str(path.relative_to(frontend_root)),
                        line_number=line_no,
                        line_text=line.rstrip(),
                        field_name=field_name,
                        match_kind="grep",
                    )
                )
    return matches


def _ast_python_consumers(
    frontend_root: Path, field_name: str
) -> list[ConsumerMatch]:
    matches: list[ConsumerMatch] = []
    for path in frontend_root.rglob("*.py"):
        if "node_modules" in path.parts or ".git" in path.parts:
            continue
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError):
            continue

        class Visitor(ast.NodeVisitor):
            def visit_Attribute(self, node: ast.Attribute) -> None:
                if isinstance(node.attr, str) and node.attr == field_name:
                    lineno = getattr(node, "lineno", 0)
                    line_text = source.splitlines()[lineno - 1] if lineno else ""
                    matches.append(
                        ConsumerMatch(
                            file_path=str(path.relative_to(frontend_root)),
                            line_number=lineno,
                            line_text=line_text.rstrip(),
                            field_name=field_name,
                            match_kind="ast",
                        )
                    )
                self.generic_visit(node)

            def visit_Constant(self, node: ast.Constant) -> None:
                if node.value == field_name:
                    lineno = getattr(node, "lineno", 0)
                    line_text = source.splitlines()[lineno - 1] if lineno else ""
                    matches.append(
                        ConsumerMatch(
                            file_path=str(path.relative_to(frontend_root)),
                            line_number=lineno,
                            line_text=line_text.rstrip(),
                            field_name=field_name,
                            match_kind="ast",
                        )
                    )
                self.generic_visit(node)

        Visitor().visit(tree)
    return matches


def locate_consumers(
    frontend_root: Path,
    field_name: str,
    *,
    use_ast: bool = True,
) -> list[ConsumerMatch]:
    """Find frontend references to an old field name."""
    matches = _grep_consumers(frontend_root, field_name)
    if use_ast:
        ast_matches = _ast_python_consumers(frontend_root, field_name)
        seen = {(m.file_path, m.line_number) for m in matches}
        for m in ast_matches:
            if (m.file_path, m.line_number) not in seen:
                matches.append(m)
    matches.sort(key=lambda m: (m.file_path, m.line_number))
    return matches


def detect_renames(
    backend_repo: Path,
    frontend_repo: Path,
    *,
    diff_text: str | None = None,
    rev_range: str = "HEAD~1..HEAD",
) -> list[RenameDetection]:
    changes = detect_field_changes(
        diff_text=diff_text,
        backend_repo=backend_repo if diff_text is None else None,
        rev_range=rev_range,
    )
    results: list[RenameDetection] = []
    for change in changes:
        consumers = locate_consumers(frontend_repo, change.old_name)
        results.append(RenameDetection(change=change, consumers=consumers))
    return results
