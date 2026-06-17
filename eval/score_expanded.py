#!/usr/bin/env python3
"""Compute FP rate from expanded eval + manual labels."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    data = json.loads((ROOT / "semantic_expanded.json").read_text())
    labels = json.loads((ROOT / "semantic_expanded_labels.json").read_text())["labels"]
    idx = 0
    tp = fp = 0
    auto_tp = auto_fp = 0
    for case in data["cases"]:
        for flag in case["semantic_flags"]:
            idx += 1
            lab = labels[str(idx)]
            if lab == "TP":
                tp += 1
            else:
                fp += 1
            if flag.get("auto_act"):
                if lab == "TP":
                    auto_tp += 1
                else:
                    auto_fp += 1
    n = tp + fp
    print(json.dumps({
        "flags_labeled": n,
        "true_positives": tp,
        "false_positives": fp,
        "fp_rate": round(fp / n, 3) if n else None,
        "auto_act_total": auto_tp + auto_fp,
        "auto_act_tp": auto_tp,
        "auto_act_fp": auto_fp,
        "auto_act_precision": round(auto_tp / (auto_tp + auto_fp), 3) if (auto_tp + auto_fp) else None,
        "candidates": data["candidates_run"],
        "prefilter_skipped": data["prefilter_skipped_llm"],
        "llm_calls": data["llm_calls_made"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
