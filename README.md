# Cross-Repo Dependency Drift Detector

Backend and frontend live in separate repos and only agree on an informal API contract. When the backend renames a field (`user_id` → `uid`), backend tests pass but the frontend still reads the old name and breaks silently in production. This tool detects that cross-repo drift and proposes a validated patch.

## Architecture (4 layers)

```
git diff  →  Layer 1: deterministic renames (grep/AST, no LLM)
          →  Layer 2a: contract-surface pre-filter (path/role rules)
          →  Layer 2b: semantic drift LLM (confidence threshold)
          →  Layer 3: reviewable diff + temp apply + rollback on fail
          →  Layer 4: JSON + markdown report
```

| Layer | Module | What it does |
|-------|--------|--------------|
| 1 | `detect_renames.py` | Parse diff, find field renames, grep frontend consumers |
| 2a | `contract_surface.py` | Include only producer/API-surface hunks; skip tests, infra, monorepo frontend |
| 2b | `detect_semantic.py` | LLM flags semantic drift (units, nullability, defaults) with confidence |
| 3 | `patch.py` + `validate.py` | Unified diff, apply in temp copy, run tests, rollback on failure |
| 4 | `report.py` | Confidence-ranked report |

## Web UI

```bash
pip install -r requirements.txt
chmod +x scripts/dev-ui.sh
./scripts/dev-ui.sh
```

Open http://127.0.0.1:5173 — **Scan** (run detector), **Demo** (5-beat walkthrough), **Eval** (live metrics).

Production build: `cd web/ui && npm install && npm run build`, then `PYTHONPATH=. python3 -m uvicorn web.server:app --port 8765`

## Quick start (CLI)

```bash
pip install -r requirements.txt
export OPENAI_API_KEY=sk-...   # optional; semantic layer only

# Deterministic rename detection + patch
PYTHONPATH=. python3 -m drift.cli \
  --backend fixtures/backend \
  --frontend fixtures/frontend \
  --patch --output-dir output

# With cached semantic result (demo-safe)
PYTHONPATH=. python3 -m drift.cli \
  --backend fixtures/backend --frontend fixtures/frontend \
  --semantic --semantic-cache fixtures/semantic_cache.json

# 5-beat screen-recordable demo (no live API)
./scripts/demo.sh
```

## Results (live eval, honest)

| Sample | Filter | Commits | LLM calls | Flags | FP rate (manual) | Auto-act precision @0.75 |
|--------|--------|---------|-----------|-------|------------------|--------------------------|
| 10-commit baseline | None | 10 | 10 | 15 | **60%** (n=15) | **57%** (n=7) |
| 10-commit | Contract-surface | 10 | 2 | 5 | **20%** (n=5) | **100%** (n=2) |
| **35-commit expanded** | Contract-surface | 35 | 18 | 56 | **48%** (n=56) | **71%** (n=28) |

The pre-filter removes 80% of LLM calls on the 10-commit sample and **49%** on the 35-commit sample (17/35 pre-filtered). **The 20% FP figure was a small-sample artifact** — at n=56, FP rate is ~48%. Auto-act is still not trustworthy without human review.

Eval data: `eval/semantic_live.json`, `eval/semantic_live_filtered.json`, `eval/semantic_expanded.json`.

## Limitations (explicit)

- **File-level, not hunk-level:** A file can be on the contract surface (e.g. `Http/Functions/Update.php`) while individual hunks are internal telemetry (`updateStats`, `connectionsTotal`). Those still reach the LLM today.
- **Monorepo boundary:** Consumer paths (`frontend/`, `*.tsx`) are marked OUT_OF_SCOPE, but separate-repo pairs remain the primary model.
- **Rename layer grep noise:** Common tokens (`id`, `value`, `time`) in backend dict diffs produce false positives; eval harness precision is not yet credible.
- **Small / biased samples:** All live semantic numbers are from PostHog + Appwrite backend repos only (n=35 commits). Not generalized to other stacks.
- **Validation depth:** Rollback works when `npm test` fails; it does not catch silent logical bugs or ESM syntax issues `node --check` misses.

## Suggested additional repo pairs (not yet cloned)

| Backend | Client/SDK | Notes |
|---------|------------|-------|
| meilisearch/meilisearch | meilisearch/meilisearch-js | Search API + JS client |
| parse-community/parse-server | parse-community/Parse-SDK-JS | Classic split backend/SDK |

## Project layout

```
drift/           core detector
eval/            eval harness + semantic results
fixtures/        demo backend/frontend git repos
web/               FastAPI + React UI
scripts/demo.sh    5-beat CLI demo
tests/           sanity + contract-surface tests
FINDINGS.md      full verification write-up
```
