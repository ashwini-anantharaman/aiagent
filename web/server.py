#!/usr/bin/env python3
"""FastAPI server for the drift detector web UI."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from drift.report import render_markdown
from drift.service import report_to_api_dict, run_scan

ROOT = Path(__file__).resolve().parent.parent
UI_DIST = Path(__file__).resolve().parent / "ui" / "dist"


class ScanRequest(BaseModel):
    backend: str
    frontend: str
    rev_range: str = "HEAD~1..HEAD"
    semantic: bool = False
    semantic_cache: str | None = None
    patch: bool = False
    run_validate: bool = True
    confidence_threshold: float = Field(default=0.75, ge=0.0, le=1.0)


app = FastAPI(title="Drift Detector", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve(path: str) -> Path:
    p = Path(path)
    if not p.is_absolute():
        p = (ROOT / p).resolve()
    return p


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "openai_configured": bool(os.environ.get("OPENAI_API_KEY"))}


@app.get("/api/presets")
def presets() -> dict:
    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(ROOT))
        except ValueError:
            return str(p)

    return {
        "demo": {
            "backend": rel(ROOT / "fixtures/backend"),
            "frontend": rel(ROOT / "fixtures/frontend"),
            "semantic_cache": rel(ROOT / "fixtures/semantic_cache.json"),
            "label": "Demo (user_id → uid)",
        },
        "no_drift": {
            "backend": rel(ROOT / "fixtures/no_drift_backend"),
            "frontend": rel(ROOT / "fixtures/no_drift_frontend"),
            "label": "No drift (control)",
        },
    }


@app.post("/api/scan")
def scan(req: ScanRequest) -> dict:
    try:
        cache = _resolve(req.semantic_cache) if req.semantic_cache else None
        report = run_scan(
            _resolve(req.backend),
            _resolve(req.frontend),
            rev_range=req.rev_range,
            semantic=req.semantic,
            semantic_cache=cache,
            confidence_threshold=req.confidence_threshold,
            patch=req.patch,
            validate=req.run_validate,
        )
        data = report_to_api_dict(report)
        data["markdown"] = render_markdown(report)
        return data
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/demo/beats")
def demo_beats() -> dict:
    """Five-beat demo narrative with live fixture state."""
    backend_head = subprocess.run(
        ["git", "-C", str(ROOT / "fixtures/backend"), "log", "-1", "--oneline"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    profile = (ROOT / "fixtures/frontend/ProfileCard.js").read_text(encoding="utf-8")
    broken_label = "undefined"
    try:
        proc = subprocess.run(
            ["node", "-e", """
const { mountProfile } = require('./fixtures/frontend/ProfileCard');
const el = { textContent: '' };
mountProfile(el, { uid: 'u-42', name: 'Ada Lovelace' });
console.log(el.textContent);
"""],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        broken_label = proc.stdout.strip() or broken_label
    except Exception:
        pass

    fixed_label = "Ada Lovelace (u-42)"
    return {
        "beats": [
            {
                "id": 1,
                "title": "Working contract (then broken)",
                "body": "Backend sends uid; frontend still reads user_id.",
                "rendered": broken_label,
                "code": profile,
            },
            {
                "id": 2,
                "title": "Innocent backend change",
                "body": "Backend renamed user_id → uid. Their tests passed.",
                "git": backend_head,
            },
            {
                "id": 3,
                "title": "Silent break",
                "body": "Frontend unchanged — field reads old name.",
                "highlight": "data.user_id",
            },
            {
                "id": 4,
                "title": "Detection",
                "body": "Layer 1 finds rename + exact consumer line.",
            },
            {
                "id": 5,
                "title": "Validated fix",
                "body": "Reviewable diff; npm test passes in temp copy.",
                "fixed_rendered": fixed_label,
            },
        ]
    }


@app.get("/api/eval/summary")
def eval_summary() -> dict:
    out: dict = {}
    for name in ("semantic_expanded", "semantic_live_filtered", "semantic_live"):
        path = ROOT / "eval" / f"{name}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            out[name] = {
                k: data[k]
                for k in (
                    "candidates_run",
                    "llm_calls_made",
                    "prefilter_skipped_llm",
                    "total_semantic_flags",
                    "above_threshold",
                    "below_threshold",
                )
                if k in data
            }
    labels = ROOT / "eval" / "semantic_expanded_labels.json"
    score_path = ROOT / "eval" / "semantic_expanded.json"
    label_path = ROOT / "eval" / "semantic_expanded_labels.json"
    if score_path.exists() and label_path.exists():
        data = json.loads(score_path.read_text())
        label_data = json.loads(label_path.read_text())["labels"]
        tp = fp = auto_tp = auto_fp = 0
        idx = 0
        for case in data.get("cases", []):
            for flag in case.get("semantic_flags", []):
                idx += 1
                lab = label_data.get(str(idx), "FP")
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
        out["expanded_manual"] = {
            "flags_labeled": n,
            "fp_rate": round(fp / n, 3) if n else None,
            "auto_act_precision": round(auto_tp / (auto_tp + auto_fp), 3)
            if (auto_tp + auto_fp)
            else None,
        }
    return out


if UI_DIST.exists():
    app.mount("/assets", StaticFiles(directory=UI_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str) -> FileResponse:
        if full_path.startswith("api"):
            raise HTTPException(status_code=404)
        index = UI_DIST / "index.html"
        if not index.exists():
            raise HTTPException(status_code=404, detail="UI not built")
        return FileResponse(index)


def main() -> None:
    import uvicorn

    uvicorn.run("web.server:app", host="127.0.0.1", port=8765, reload=True)


if __name__ == "__main__":
    main()
