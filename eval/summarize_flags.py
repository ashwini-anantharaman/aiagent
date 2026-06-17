#!/usr/bin/env python3
"""Helper: summarize expanded semantic eval + slot for manual TP/FP labels."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path, default=Path("eval/semantic_expanded.json"), nargs="?")
    args = parser.parse_args()
    data = json.loads(args.results.read_text(encoding="utf-8"))
    print(f"Candidates: {data.get('candidates_run')}  LLM calls: {data.get('llm_calls_made')}  Flags: {data.get('total_semantic_flags')}")
    idx = 0
    for case in data.get("cases", []):
        if not case.get("semantic_flags"):
            continue
        for flag in case["semantic_flags"]:
            idx += 1
            print(f"\n--- Flag {idx} {case['repo']} {case['commit']} ---")
            print(flag.get("description", "")[:200])
            print(f"confidence={flag.get('confidence')} auto={flag.get('auto_act')} fields={flag.get('affected_fields')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
