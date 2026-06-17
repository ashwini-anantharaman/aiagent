"""Parse unified git diffs and extract field renames/removals."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable


@dataclass(frozen=True)
class FieldChange:
    old_name: str
    new_name: str | None  # None means removed
    file_path: str
    line_context: str = ""


@dataclass
class ParsedDiff:
    raw: str
    changes: list[FieldChange] = field(default_factory=list)


# Quoted keys in JSON, Python, JS/TS object literals, etc.
_KEY_RE = re.compile(r"""['"]([a-zA-Z_][\w]*)['"]\s*:""")
_REMOVED_LINE = re.compile(r"^-\s*(.*)$")
_ADDED_LINE = re.compile(r"^\+\s*(.*)$")


def _extract_keys(line: str) -> list[str]:
    return _KEY_RE.findall(line)


def _pair_renames_in_hunk(
    removed: list[tuple[int, str, list[str]]],
    added: list[tuple[int, str, list[str]]],
    file_path: str,
) -> list[FieldChange]:
    """Pair removed/added keys on nearby lines as renames."""
    changes: list[FieldChange] = []
    used_added: set[int] = set()

    for _r_line_no, r_text, r_keys in removed:
        for r_key in r_keys:
            best_idx: int | None = None
            best_dist = 3
            for idx, (a_line_no, a_text, a_keys) in enumerate(added):
                if idx in used_added:
                    continue
                if r_key in a_keys:
                    continue
                for a_key in a_keys:
                    if a_key == r_key:
                        continue
                    dist = abs(a_line_no - _r_line_no)
                    if dist <= best_dist:
                        best_dist = dist
                        best_idx = idx

            if best_idx is not None:
                _, a_text, a_keys = added[best_idx]
                used_added.add(best_idx)
                new_key = next(k for k in a_keys if k != r_key)
                changes.append(
                    FieldChange(
                        old_name=r_key,
                        new_name=new_key,
                        file_path=file_path,
                        line_context=f"- {r_text.strip()} / + {a_text.strip()}",
                    )
                )
            else:
                changes.append(
                    FieldChange(
                        old_name=r_key,
                        new_name=None,
                        file_path=file_path,
                        line_context=r_text.strip(),
                    )
                )

    return changes


def parse_unified_diff(diff_text: str) -> ParsedDiff:
    """Extract rename/removal candidates from a unified diff."""
    result = ParsedDiff(raw=diff_text)
    current_file = ""
    removed: list[tuple[int, str, list[str]]] = []
    added: list[tuple[int, str, list[str]]] = []
    line_no = 0

    def flush_hunk() -> None:
        nonlocal removed, added
        if removed or added:
            result.changes.extend(
                _pair_renames_in_hunk(removed, added, current_file)
            )
        removed = []
        added = []

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            flush_hunk()
            match = re.search(r"b/(.+)$", line)
            current_file = match.group(1) if match else ""
            continue
        if line.startswith("+++ ") or line.startswith("--- "):
            continue
        if line.startswith("@@"):
            flush_hunk()
            match = re.search(r"\+(\d+)", line)
            line_no = int(match.group(1)) if match else 0
            continue

        if line.startswith("-") and not line.startswith("---"):
            text = line[1:]
            keys = _extract_keys(text)
            if keys:
                removed.append((line_no, text, keys))
            line_no += 1
            continue

        if line.startswith("+") and not line.startswith("+++"):
            text = line[1:]
            keys = _extract_keys(text)
            if keys:
                added.append((line_no, text, keys))
            line_no += 1
            continue

        if not line.startswith("\\"):
            line_no += 1

    flush_hunk()
    return _dedupe_changes(result)


def _dedupe_changes(parsed: ParsedDiff) -> ParsedDiff:
    seen: set[tuple[str, str, str | None]] = set()
    unique: list[FieldChange] = []
    for change in parsed.changes:
        key = (change.file_path, change.old_name, change.new_name)
        if key in seen:
            continue
        seen.add(key)
        unique.append(change)
    parsed.changes = unique
    return parsed


def merge_changes(changes: Iterable[FieldChange]) -> list[FieldChange]:
    return _dedupe_changes(ParsedDiff(raw="", changes=list(changes))).changes
