"""Layer 2: LLM semantic drift detection with confidence scores."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from drift.contract_surface import (
    ContractSurfaceConfig,
    SurfaceFilterResult,
    filter_diff_for_semantic,
)


@dataclass
class SemanticDrift:
    description: str
    change_type: str
    affected_fields: list[str]
    confidence: float
    evidence: str
    auto_act: bool


@dataclass
class SemanticDriftResult:
    drifts: list[SemanticDrift]
    surface_filter: SurfaceFilterResult | None = None
    skipped_reason: str | None = None


_SYSTEM_PROMPT = """You detect API contract semantic drift between backend and frontend.
Focus on meaning changes that types may not catch: units (dollars vs cents), nullability,
enum value changes, pagination semantics, default value changes, and field semantics.
Ignore simple renames — those are handled deterministically elsewhere.
Return JSON only."""


def _parse_json_content(content: str) -> Any:
    text = content.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)```\s*$", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


def _normalize_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        if "drifts" in payload and isinstance(payload["drifts"], list):
            return [item for item in payload["drifts"] if isinstance(item, dict)]
        if "change" in payload or "description" in payload:
            return [payload]
    return []


def detect_semantic_drift(
    diff_text: str,
    commit_message: str = "",
    *,
    confidence_threshold: float = 0.75,
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
    cache_path: str | None = None,
    surface_config: ContractSurfaceConfig | None = None,
    surface_config_path: str | Path | None = None,
    apply_surface_filter: bool = True,
) -> list[SemanticDrift]:
    """Backward-compatible: returns drift list only. Use detect_semantic_drift_detailed for filter metadata."""
    return detect_semantic_drift_detailed(
        diff_text,
        commit_message,
        confidence_threshold=confidence_threshold,
        model=model,
        api_key=api_key,
        cache_path=cache_path,
        surface_config=surface_config,
        surface_config_path=surface_config_path,
        apply_surface_filter=apply_surface_filter,
    ).drifts


def detect_semantic_drift_detailed(
    diff_text: str,
    commit_message: str = "",
    *,
    confidence_threshold: float = 0.75,
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
    cache_path: str | None = None,
    surface_config: ContractSurfaceConfig | None = None,
    surface_config_path: str | Path | None = None,
    apply_surface_filter: bool = True,
) -> SemanticDriftResult:
    """
    One LLM call per diff batch, after contract-surface pre-filter.
    Uses OpenAI JSON mode when available.
    """
    if cache_path and os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cached = json.load(f)
        return SemanticDriftResult(
            drifts=[_to_drift(item, confidence_threshold) for item in cached],
            skipped_reason="loaded from cache (surface filter not re-applied)",
        )

    cfg = surface_config
    if cfg is None and surface_config_path:
        cfg = ContractSurfaceConfig.from_json(Path(surface_config_path))
    if cfg is None:
        cfg = ContractSurfaceConfig.defaults()

    surface: SurfaceFilterResult | None = None
    llm_diff = diff_text
    if apply_surface_filter:
        surface = filter_diff_for_semantic(diff_text, cfg)
        if not surface.llm_eligible:
            reason = "no contract-surface changes"
            if surface.original_paths and not surface.included_paths:
                verdicts = {c.verdict.value for c in surface.classifications}
                reason = f"pre-filter removed all files ({', '.join(sorted(verdicts))})"
            return SemanticDriftResult(
                drifts=[],
                surface_filter=surface,
                skipped_reason=reason,
            )
        llm_diff = surface.filtered_diff

    key = api_key or os.environ.get("OPENAI_API_KEY")
    if not key:
        return SemanticDriftResult(
            drifts=[],
            surface_filter=surface,
            skipped_reason="OPENAI_API_KEY not set",
        )

    try:
        from openai import OpenAI
    except ImportError:
        return SemanticDriftResult(
            drifts=[],
            surface_filter=surface,
            skipped_reason="openai package not installed",
        )

    client = OpenAI(api_key=key)
    user_prompt = (
        "Analyze this backend diff and commit message for semantic API drift.\n\n"
        f"COMMIT MESSAGE:\n{commit_message or '(none)'}\n\n"
        f"DIFF (contract-surface hunks only):\n{llm_diff[:12000]}\n\n"
        'Respond with JSON: {"drifts":[{"description":"...",'
        '"change_type":"units|nullability|enum|pagination|default|other",'
        '"affected_fields":["field"],"confidence":0.0,"evidence":"..."}]}'
    )

    response = client.chat.completions.create(
        model=model,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    )
    content = response.choices[0].message.content or "{}"
    try:
        payload = _parse_json_content(content)
    except json.JSONDecodeError:
        return SemanticDriftResult(
            drifts=[],
            surface_filter=surface,
            skipped_reason="LLM returned invalid JSON",
        )

    items = _normalize_items(payload)
    drifts = [_to_drift(item, confidence_threshold) for item in items]

    if cache_path:
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump([item.__dict__ for item in drifts], f, indent=2)

    return SemanticDriftResult(drifts=drifts, surface_filter=surface)


def _to_drift(item: dict[str, Any], threshold: float) -> SemanticDrift:
    confidence = float(item.get("confidence", 0.0))
    fields = item.get("affected_fields") or item.get("fields") or []
    if isinstance(fields, str):
        fields = [fields]
    return SemanticDrift(
        description=str(item.get("description", "")),
        change_type=str(item.get("change_type", "other")),
        affected_fields=[str(f) for f in fields],
        confidence=confidence,
        evidence=str(item.get("evidence", "")),
        auto_act=confidence >= threshold,
    )
