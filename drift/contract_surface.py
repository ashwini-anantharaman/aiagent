"""Deterministic contract-surface pre-filter before semantic LLM analysis."""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path, PurePosixPath


class FileRole(str, Enum):
    PRODUCER = "producer"
    CONSUMER = "consumer"
    UNKNOWN = "unknown"


class SurfaceVerdict(str, Enum):
    INCLUDE = "include"  # contract surface — pass to LLM
    EXCLUDE = "exclude"  # tests, infra, internal, comment-only, etc.
    OUT_OF_SCOPE = "out_of_scope"  # consumer-side monorepo code


@dataclass
class ContractSurfaceConfig:
    """Configurable glob patterns (POSIX paths, case-sensitive)."""

    producer_include: list[str] = field(default_factory=list)
    consumer_patterns: list[str] = field(default_factory=list)
    exclude_patterns: list[str] = field(default_factory=list)

    @classmethod
    def defaults(cls) -> ContractSurfaceConfig:
        return cls(
            producer_include=[
                # HTTP / RPC handlers
                "**/Http/**",
                "**/http/**",
                "**/routes/**",
                "**/route/**",
                "**/router/**",
                "**/routers/**",
                "**/controllers/**",
                "**/controller/**",
                "**/handlers/**",
                "**/handler/**",
                "**/endpoints/**",
                "**/api/**",
                # Serializers / DTOs / response models
                "**/serializers/**",
                "**/serializer/**",
                "**/dto/**",
                "**/dtos/**",
                "**/DTO/**",
                "**/responses/**",
                "**/response/**",
                "**/Resources/**",
                "**/resources/**",
                # Schema / contract definitions
                "**/schemas/**",
                "**/schema/**",
                "**/openapi/**",
                "**/swagger/**",
                "**/*.openapi.*",
                "**/*.swagger.*",
                "**/openapi.*",
                "**/swagger.*",
                "**/*.graphql",
                "**/*.gql",
                "**/*.proto",
                "**/json-schema/**",
                "**/*schema*.json",
                # Public SDK / published types
                "**/sdk/**/types/**",
                "**/sdk/**/interfaces/**",
                "**/types/public/**",
                "**/interfaces/api/**",
                # App entrypoints (websocket, realtime gateways)
                "app/*.php",
                "**/realtime.php",
                "**/gateway/**",
            ],
            consumer_patterns=[
                # Frontend / client code inside monorepos
                "**/frontend/**",
                "**/client/**",
                "**/clients/**",
                "**/storefront/**",
                "**/ui/**",
                "**/components/**",
                "**/pages/**",
                "**/scenes/**",
                "**/hooks/**",
                "**/views/**",
                "**/templates/**",
                "**/*.tsx",
                "**/*.jsx",
                "**/*.vue",
                "**/sdk-for-*/**",
            ],
            exclude_patterns=[
                # Tests & fixtures
                "**/test/**",
                "**/tests/**",
                "**/testing/**",
                "**/spec/**",
                "**/__tests__/**",
                "**/fixtures/**",
                "**/fixture/**",
                "**/mock/**",
                "**/mocks/**",
                "**/*_test.py",
                "**/test_*.py",
                "**/*.test.ts",
                "**/*.test.tsx",
                "**/*.test.js",
                "**/*.spec.ts",
                "**/*.spec.tsx",
                # Build / infra / config
                "**/.github/**",
                "**/docker/**",
                "**/Dockerfile*",
                "**/docker-compose*",
                "**/ci/**",
                "**/.circleci/**",
                "**/Jenkinsfile",
                "**/terraform/**",
                "**/helm/**",
                "**/k8s/**",
                "**/deploy/**",
                "**/workflows/**",
                # Dependency lockfiles & package metadata
                "**/*.lock",
                "**/composer.lock",
                "**/package-lock.json",
                "**/pnpm-lock.yaml",
                "**/yarn.lock",
                "composer.json",
                "**/migrations/**",
                "**/management/commands/**",
            ],
        )

    @classmethod
    def from_json(cls, path: Path) -> ContractSurfaceConfig:
        data = json.loads(path.read_text(encoding="utf-8"))
        base = cls.defaults()
        return cls(
            producer_include=base.producer_include + data.get("producer_include", []),
            consumer_patterns=base.consumer_patterns + data.get("consumer_patterns", []),
            exclude_patterns=base.exclude_patterns + data.get("exclude_patterns", []),
        )


@dataclass
class FileClassification:
    path: str
    role: FileRole
    verdict: SurfaceVerdict
    reasons: list[str]
    comment_only: bool = False
    error_handling_only: bool = False


@dataclass
class SurfaceFilterResult:
    original_paths: list[str]
    included_paths: list[str]
    filtered_diff: str
    classifications: list[FileClassification]
    llm_eligible: bool

    @property
    def removed_before_llm(self) -> int:
        return len(self.original_paths) - len(self.included_paths)


def _normalize_path(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).as_posix().lstrip("./")


def _matches_globs(path: str, patterns: list[str]) -> bool:
    p = _normalize_path(path)
    name = PurePosixPath(p).name
    for pattern in patterns:
        pat = pattern.replace("\\", "/")
        if fnmatch.fnmatch(p, pat) or fnmatch.fnmatch(name, pat):
            return True
        # pathlib-style ** matching
        if PurePosixPath(p).match(pat):
            return True
    return False


_COMMENT_LINE = re.compile(
    r"^\s*("
    r"#.*|"  # Python/shell
    r"//.*|"  # JS/TS/C++
    r"/\*.*\*/|"  # inline block
    r"\*.*|"  # block comment continuation
    r"<!--.*-->|"  # HTML
    r"\"\"\".*\"\"\"|'''.+'''|"  # single-line docstrings (approx)
    r")$"
)

_ERROR_HANDLING_LINE = re.compile(
    r"\b(raise|except|catch|try:|throw|Rethrow|QueryError|ValueError|"
    r"HTTPException|ApiException|DoesNotExist)\b|"
    r"^\s*from\s+.+\s+import\s+.*(Error|Exception)",
    re.IGNORECASE,
)

_IMPORT_ONLY = re.compile(r"^\s*(import|from)\s+")


def _strip_diff_prefix(line: str) -> str:
    if line.startswith(("+++", "---", "@@", "diff --git", "index ", "new file", "deleted file")):
        return ""
    if line.startswith(("+", "-")):
        return line[1:]
    if line.startswith("\\"):
        return ""
    return line


def _hunk_is_comment_only(hunk_lines: list[str]) -> bool:
    changed = [_strip_diff_prefix(ln) for ln in hunk_lines if ln.startswith(("+", "-"))]
    changed = [ln for ln in changed if ln.strip()]
    if not changed:
        return True
    for ln in changed:
        stripped = ln.strip()
        if not stripped:
            continue
        if _COMMENT_LINE.match(stripped):
            continue
        # multiline docstring open/close only
        if stripped in ('"""', "'''", '"""', "'''"):
            continue
        return False
    return True


def _hunk_is_error_handling_only(hunk_lines: list[str]) -> bool:
    changed = [_strip_diff_prefix(ln) for ln in hunk_lines if ln.startswith(("+", "-"))]
    substantive = []
    for ln in changed:
        stripped = ln.strip()
        if not stripped or _COMMENT_LINE.match(stripped):
            continue
        if _IMPORT_ONLY.match(stripped) and re.search(r"(Error|Exception)", stripped):
            substantive.append(ln)
            continue
        if _IMPORT_ONLY.match(stripped):
            continue
        substantive.append(ln)
    if not substantive:
        return False
    return all(_ERROR_HANDLING_LINE.search(ln) for ln in substantive)


def _split_diff_by_file(diff_text: str) -> dict[str, list[str]]:
    files: dict[str, list[str]] = {}
    current_file = ""
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_lines
        if current_file:
            files[current_file] = current_lines
        current_lines = []

    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            flush()
            match = re.search(r"b/(.+?)(?:\s|$)", line)
            current_file = _normalize_path(match.group(1)) if match else ""
            current_lines = [line]
            continue
        if current_file:
            current_lines.append(line)
    flush()
    return files


def classify_file(
    path: str,
    hunk_lines: list[str],
    config: ContractSurfaceConfig,
) -> FileClassification:
    reasons: list[str] = []
    comment_only = _hunk_is_comment_only(hunk_lines)
    error_only = _hunk_is_error_handling_only(hunk_lines)

    if _matches_globs(path, config.exclude_patterns):
        return FileClassification(
            path=path,
            role=FileRole.UNKNOWN,
            verdict=SurfaceVerdict.EXCLUDE,
            reasons=["matches exclude pattern (tests/infra/internal/build)"],
            comment_only=comment_only,
            error_handling_only=error_only,
        )

    is_consumer = _matches_globs(path, config.consumer_patterns)
    is_producer = _matches_globs(path, config.producer_include)

    if is_consumer and not is_producer:
        return FileClassification(
            path=path,
            role=FileRole.CONSUMER,
            verdict=SurfaceVerdict.OUT_OF_SCOPE,
            reasons=["consumer-side path in monorepo (not a drift source)"],
            comment_only=comment_only,
            error_handling_only=error_only,
        )

    if is_consumer and is_producer:
        # Rare overlap (e.g. api client inside frontend/) — treat as consumer
        return FileClassification(
            path=path,
            role=FileRole.CONSUMER,
            verdict=SurfaceVerdict.OUT_OF_SCOPE,
            reasons=["consumer path takes precedence over producer pattern overlap"],
            comment_only=comment_only,
            error_handling_only=error_only,
        )

    if comment_only:
        return FileClassification(
            path=path,
            role=FileRole.PRODUCER if is_producer else FileRole.UNKNOWN,
            verdict=SurfaceVerdict.EXCLUDE,
            reasons=["comment or docstring only change"],
            comment_only=True,
            error_handling_only=error_only,
        )

    if error_only:
        return FileClassification(
            path=path,
            role=FileRole.UNKNOWN,
            verdict=SurfaceVerdict.EXCLUDE,
            reasons=["error-handling-only change (no contract field semantics)"],
            comment_only=comment_only,
            error_handling_only=True,
        )

    if is_producer:
        return FileClassification(
            path=path,
            role=FileRole.PRODUCER,
            verdict=SurfaceVerdict.INCLUDE,
            reasons=["matches producer contract-surface pattern"],
            comment_only=comment_only,
            error_handling_only=error_only,
        )

    return FileClassification(
        path=path,
        role=FileRole.UNKNOWN,
        verdict=SurfaceVerdict.EXCLUDE,
        reasons=["not on contract surface (internal utility / non-API code)"],
        comment_only=comment_only,
        error_handling_only=error_only,
    )


def filter_diff_for_semantic(
    diff_text: str,
    config: ContractSurfaceConfig | None = None,
) -> SurfaceFilterResult:
    cfg = config or ContractSurfaceConfig.defaults()
    per_file = _split_diff_by_file(diff_text)
    classifications: list[FileClassification] = []
    included_hunks: list[str] = []

    for path, lines in per_file.items():
        clf = classify_file(path, lines, cfg)
        classifications.append(clf)
        if clf.verdict == SurfaceVerdict.INCLUDE:
            included_hunks.extend(lines)

    return SurfaceFilterResult(
        original_paths=list(per_file.keys()),
        included_paths=[c.path for c in classifications if c.verdict == SurfaceVerdict.INCLUDE],
        filtered_diff="".join(included_hunks),
        classifications=classifications,
        llm_eligible=bool(included_hunks) and bool("".join(included_hunks).strip()),
    )


def explain_classification(path: str, hunk_lines: list[str], config: ContractSurfaceConfig | None = None) -> dict:
    clf = classify_file(path, hunk_lines, config or ContractSurfaceConfig.defaults())
    return asdict(clf)
