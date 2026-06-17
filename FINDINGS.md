# Drift Detector — Verification & Eval Findings

**Date:** 2026-06-16  
**Scope:** Sanity checks (Part 1), real-repo eval (Part 2), live semantic layer (Part 3)  
**Bottom line:** Layer 1 works for simple quoted-key renames on small fixtures. The initial eval metrics (100% precision/recall) are **misleading** due to circular ground truth and grep noise. The tool is **not** production-ready for real cross-repo contract drift without major filtering and independent labeling.

---

## Part 1 — Sanity Checks

### 1. No-drift pair (zero breakages, no hallucinated fix)

**Setup:** `fixtures/no_drift_backend` + `fixtures/no_drift_frontend` — backend commit only adds a comment; fields stay `item_id` / `title`.

**CLI output:**
```
Detected 0 field change(s); 0 affect the frontend.
```

**Report (`output/sanity_no_drift/drift_report.md`):**
- Layer 1: _No field renames/removals detected._
- Layer 3: _No patch generated._

**Verdict:** PASS — does not hallucinate drift or patches when there is no field change in the diff.

---

### 2. Bad patch → validation fails → rollback

**Setup:** Intentionally prepend `throw new Error('intentional bad patch')` to `ProfileCard.js`, apply via `apply_plan_to_temp()` with default validation (`npm test`).

**Output:**
```
applied: False
temp_dir after failure: None
validation passed: False
  check npm test --if-present: passed=False rc=1
```

**Automated test:** `tests/sanity_checks.py::RollbackSanity` — 5/5 sanity tests pass.

**Verdict:** PASS — rollback works when `npm test` fails.

**Caveat (important):** `node --check` does **not** catch `export functon` typos on ESM files without `"type":"module"`. Validation is only as strong as the repo's test script. A wrong-but-runtime-silent rename could still pass validation.

---

### 3. Generic rename detection (not hardcoded to `user_id` → `uid`)

**No detector code was changed.** A separate diff file was used:

`fixtures/diffs/created_at_rename.diff`:
```diff
-            "created_at": self.created_at,
+            "createdAt": self.created_at,
```

**Output:**
```
created_at -> createdAt in schemas/event.py
Frontend consumers:
  EventList.js:2  const when = event.created_at;
```

**Verdict:** PASS — `diff_parser` and `detect_renames` are generic; `user_id` appears only in demo fixtures/tests, not in detector logic.

---

## Part 2 — Real-Repo Eval

### 4. Repo pairs proposed (10 + 1 fixture)

| Label | Backend | Frontend / SDK | Clone status |
|-------|---------|------------------|--------------|
| demo-user-id-rename | `fixtures/backend` | `fixtures/frontend` | OK (local) |
| posthog | PostHog/posthog | PostHog/posthog-js | OK |
| appwrite | appwrite/appwrite | appwrite/sdk-for-web | OK |
| meilisearch | meilisearch/meilisearch | meilisearch/meilisearch-js | OK |
| parse | parse-community/parse-server | parse-community/Parse-SDK-JS | OK |
| pocketbase | pocketbase/pocketbase | pocketbase/js-sdk | OK |
| supabase-postgrest | supabase/postgrest | supabase/supabase-js | OK |
| medusa | medusajs/medusa | medusajs/medusa-js | **FAILED** — repo not found (SDK is monorepo subfolder) |
| tailscale | tailscale/tailscale | tailscale/tailscale-client-js | **FAILED** — repo not found |
| gotify | gotify/server | gotify/gotify-ui | **FAILED** — repo not found |
| directus | directus/directus | directus/sdk | **FAILED** — SDK lives inside monorepo |

**Honest note:** Many "backend + client" pairs are monorepos today. Truly separate repos are rarer than the build plan assumes; 4/10 GitHub URLs were wrong or obsolete.

**Better candidates for a follow-up eval:**
- PostHog/posthog + PostHog/posthog-js (works)
- appwrite/appwrite + appwrite/sdk-for-web (works)
- meilisearch/meilisearch + meilisearch/meilisearch-js (works)
- parse-community/parse-server + parse-community/Parse-SDK-JS (works)
- pocketbase/pocketbase + pocketbase/js-sdk (works)
- calcom/cal.com (monorepo — split paths, not split repos)
- medusajs/medusa + medusajs/nextjs-starter-commerce (storefront, not SDK)
- novuhq/novu + novuhq/novu-node (API client)
- nhost/nhost + nhost/nhost-js
- apollographql/apollo-server (archived) + apollographql/apollo-client

---

### 5–6. Eval results — **do not trust the headline numbers**

**Raw output (`eval/metrics.json`):**
```json
{
  "rename_precision": 1.0,
  "rename_recall": 1.0,
  "ground_truth_drift_cases": 174,
  "true_positives": 174,
  "false_positives": 0,
  "false_negatives": 0
}
```

**These numbers are invalid.** Reasons:

#### A. Circular ground truth (methodology bug)

`eval/run_eval_rigorous.py` defines:
- **Ground truth** `frontend_uses_old` → calls `locate_consumers()` (grep)
- **Detector** `detector_found_consumer` → calls `detect_renames()` → same `locate_consumers()` (grep)

The detector cannot disagree with ground truth on the same field name. **Precision/recall are tautological**, not measured.

#### B. Diff parser fires on non-contract changes

Of 232 "field change events":
- **190 are removals** (`new_name: null`) from arbitrary dict keys in backend code
- **110 use ultra-common tokens** (`id`, `time`, `value`, `name`, `url`, `version`, …)
- **117 events have >20 grep hits** in the frontend — e.g. PostHog `value` → **3,063** consumer matches

These are not API contract drift; they are **grep collisions** on common English/programming words.

#### C. Plausible rename cases after heuristic filter

Filtering to: actual renames + 1–20 consumer hits + frontend uses old name → **5 cases**, only **1** is clearly real:

| Repo | Field change | Consumers | Assessment |
|------|--------------|-----------|------------|
| demo-user-id-rename | `user_id` → `uid` | 1 | **True contract drift** (fixture) |
| appwrite | `source` → `description` in `composer.lock` | 13 | **False positive** — PHP lockfile metadata, not API schema |

**Honest rename precision on plausible cases: ~1/5 = 20%** (and that's with a generous manual filter).

#### D. Repos with zero events

`medusa`, `tailscale`, `gotify`, `directus` contributed nothing (clone errors). `tailscale` backend cloned but frontend failed.

---

### Rename layer — honest capability summary

| Scenario | Result |
|----------|--------|
| Quoted-key rename in unified diff (`"foo":` → `"bar":`) | Works |
| Second rename (`created_at` → `createdAt`) without code changes | Works |
| No drift | Correctly silent |
| Computed key access `data["user" + "_id"]` | **Miss** (grep blind spot) |
| Destructuring `const { user_id: id } = data` | Found (string match) |
| Default param `field = "user_id"` | Found (string in source, not proven runtime use) |
| Common words (`value`, `time`, `id`) in backend dict diffs | **Massive false-positive noise** |
| Lockfiles, tests, internal backend-only files | Treated as contract changes |
| Monorepo pairs | Not supported (tool assumes separate roots) |

**Rename precision/recall (honest):** Not computable from current harness. Manual estimate on filtered sample: **high recall on literal `field` access, very low precision on real repos** due to token noise.

---

## Part 3 — Live Semantic Layer

### Run completed (10 candidates, 15 flags, no cache)

**Output:** `eval/semantic_live.json`  
**Model:** `gpt-4o-mini`, `temperature=0`, JSON mode  
**Threshold:** 0.75 (`auto_act` when confidence ≥ 0.75)

| Metric | Value |
|--------|-------|
| Candidates run | 10 (5 posthog + 5 appwrite commits) |
| Total semantic flags | 15 |
| Above threshold (auto-act) | 7 |
| Below threshold (human review) | 8 |

### Manual labeling (cross-repo API contract drift)

Each flag was reviewed against the actual git diff. Labels: **TP** = real client-visible contract/meaning change; **FP** = internal refactor, infra, comment-only, or same-repo frontend code.

| # | Repo | Confidence | Auto? | Verdict | Why |
|---|------|------------|-------|---------|-----|
| 1 | posthog | 0.80 | yes | **FP** | HogQL internal `ValueError` → `QueryError`; not an SDK field change |
| 2 | posthog | 0.90 | yes | **TP** | Feature flag `COHORT_CALCULATION_HISTORY` removed; affects `hasCalculationHistoryAccess` |
| 3 | posthog | 0.80 | yes | **TP** | Feature flag removal changes available `UpdateVariants` UI option |
| 4 | posthog | 0.80 | yes | **FP** | Kafka topic `KAFKA_FLAGS_CACHE_INVALIDATION` — backend infra |
| 5 | posthog | 0.70 | no | **FP** | Dual-write cache mechanism — internal |
| 6 | posthog | 0.60 | no | **FP** | Internal `_kafka_dual_write_enabled` nullability |
| 7 | posthog | 0.80 | yes | **FP** | React component refactor **inside posthog monorepo** — not cross-repo API |
| 8 | posthog | 0.70 | no | **FP** | Same frontend-only component change |
| 9 | appwrite | 0.80 | yes | **TP** | API payload `user` object → `sanitizedUser` (response shape change) |
| 10 | appwrite | 0.70 | no | **TP** | `teamId` param `string` → `?string` (nullability) |
| 11 | appwrite | 0.60 | no | **FP** | Internal stats counter logic, not client contract |
| 12 | appwrite | 0.70 | no | **FP** | Comment clarification only — no behavior change |
| 13 | appwrite | 0.80 | yes | **TP** | `providerRepositoryId` omit-on-null preserves VCS values (behavior change) |
| 14 | appwrite | 0.70 | no | **TP** | Default-value semantics for `providerBranch` / `providerRootDirectory` |
| 15 | appwrite | 0.60 | no | **FP** | Internal `isConnected` derivation — borderline, scored FP |

**Manual counts:** 6 TP, 9 FP → **FP rate = 60%** (9/15)

**At 0.75 threshold (auto-act only):** 4 TP, 3 FP among 7 flags → **precision = 57%** (4/7)

### Examples — right vs wrong

**Right (TP):** Appwrite commit `c38a4994` — LLM flagged `user` → `sanitizedUser` in websocket payload. Diff confirms `$user` replaced with `$sanitizedUser`. A client parsing the full user object would break.

**Right (TP):** PostHog commit `ea1a4040` — removal of `COHORT_CALCULATION_HISTORY` feature flag that gated `hasCalculationHistoryAccess`. Real client-visible behavior change.

**Wrong (FP):** PostHog commit `30813dc1` — flagged `team_id` semantic drift, but diff is HogQL `Team.DoesNotExist` → `QueryError`. Error-type refactor, not a field rename or unit change. Overconfident at 0.80.

**Wrong (FP):** PostHog commit `13c0f73b` — flagged `getDistinctIdName` at 0.80 with auto-act. Diff is a **frontend React PR inside the posthog monorepo**. Layer 2 has no concept of "this isn't an API diff" and can't see the separate SDK repo.

### Live semantic verdict (before contract-surface filter)

The semantic layer **does find real contract changes** (Appwrite nullability, sanitized payloads, feature-flag removals). But **60% of flags are noise** on this sample — internal infra, monorepo frontend diffs, and comment-only changes. At the 0.75 threshold, auto-act precision is **~57%**, which is too low to trust without human review.

**Latency/cost (before):** 10 LLM calls, ~114 seconds total wall time.

---

## Part 3b — Contract-Surface Pre-Filter (deterministic, before LLM)

**Module:** `drift/contract_surface.py`  
**Config:** `drift/contract_surface.defaults.json` (optional overrides; merges with built-in globs)  
**Integration:** `detect_semantic.py` calls `filter_diff_for_semantic()` before any OpenAI request.

### Classification rules (principled, not repo-specific)

| Step | Rule | Example outcome |
|------|------|-----------------|
| 1 | `exclude_patterns` → EXCLUDE | `**/test/**`, `**/.github/**`, `**/*.lock` |
| 2 | `consumer_patterns` → OUT_OF_SCOPE | `**/frontend/**`, `**/*.tsx`, `**/scenes/**` |
| 3 | Comment-only hunks → EXCLUDE | Appwrite `6e581014` Http handler comment trim |
| 4 | Error-handling-only hunks → EXCLUDE | `raise`/`except`/`Error` lines only |
| 5 | `producer_include` match → INCLUDE | `**/Http/**`, `**/controllers/**`, `**/*.proto`, `app/*.php` |
| 6 | Else → EXCLUDE (internal utility) | `posthog/hogql/database/database.py`, `posthog/kafka_client/topics.py` |

No hardcoded `hogql` or `kafka` deny lists — Kafka routing is excluded because it does **not** match any `producer_include` pattern (internal plumbing).

### Previously failing cases — classification proof

**HogQL `team_id` FP (`posthog` `30813dc1`):**
```
posthog/hogql/database/database.py
  verdict=exclude  role=unknown
  reasons=['not on contract surface (internal utility / non-API code)']
```
Not excluded by name match — path is not a route/serializer/schema file. LLM never called.

**`getDistinctIdName` React FP (`posthog` `13c0f73b`):**
```
frontend/src/scenes/feature-flags/FeatureFlagReleaseConditions.tsx
  verdict=out_of_scope  role=consumer
  reasons=['consumer-side path in monorepo (not a drift source)']
```
Excluded by `**/frontend/**` + `**/*.tsx` consumer patterns. LLM never called.

### BEFORE vs AFTER (same 10 commits, live LLM, no cache)

| Metric | Before filter | After filter | Change |
|--------|---------------|--------------|--------|
| LLM calls | 10 | **2** | −80% |
| Total semantic flags | 15 | **5** | −67% |
| Flags above 0.75 (auto-act) | 7 | **2** | −71% |
| Candidates pre-filtered (no LLM) | 0 | **8** | +8 |
| **Manual FP rate** | **60%** (9/15) | **20%** (1/5) | −40 pp |
| **Auto-act precision** | **57%** (4/7) | **100%** (2/2) | +43 pp |

**After-filter flags (manual labels):**

| Commit | Flag | Verdict |
|--------|------|---------|
| appwrite `c38a4994` | `user` → `sanitizedUser` | **TP** (auto) |
| appwrite `c38a4994` | `teamId` nullability | **TP** |
| appwrite `c38a4994` | `connectionsTotal` stats logic | **FP** |
| appwrite `a553db94` | `providerRepositoryId` preserve-on-null | **TP** (auto) |
| appwrite `a553db94` | `providerBranch` / `providerRootDirectory` defaults | **TP** |

**Honest caveats:**
- PostHog frontend-only commits (`ea1a4040`, `be8d5af7`) were labeled TP before but are **consumer-side monorepo changes** — correctly suppressed now, but not the same as "fixed an FP" (they were never cross-repo backend drift).
- Remaining **20% FP** (`connectionsTotal`) is internal telemetry logic inside an Http handler file that *is* contract-surface by path. Fixing that needs finer-grained hunk analysis, not path rules alone.
- **2 LLM calls** vs 10 — large cost/latency win (~14s vs ~114s on this sample).

**Output:** `eval/semantic_live_filtered.json`

---

## Where It Breaks (summary)

1. **Eval harness is broken** — circular ground truth produces fake 100% metrics.
2. **Diff parser is naive** — any `"key":` in a removed/added line is a "field change"; no API-path filtering despite comments suggesting it.
3. **Grep consumer location** — misses computed keys; floods on common tokens; cannot trace data flow.
4. **Cross-repo assumption** — many OSS projects are monorepos; 4/10 clone URLs failed.
5. **Validation is weak** — `npm test --if-present` passes silent logical bugs; `node --check` misses ESM syntax issues.
6. **Real drift is rare and noisy** — 232 automated "events", ~1 legitimate contract rename found (the fixture).
7. **Semantic layer (expanded n=56): ~48% FP** — pre-filter helps cost/latency but does not make auto-act safe; file-level granularity leaves telemetry hunks in Http handlers.

---

## Closeout — Task 1 re-verification (2026-06-16)

### 1a. No drift — PASS

```
$ python3 -m drift.cli --backend fixtures/no_drift_backend --frontend fixtures/no_drift_frontend --patch
Detected 0 field change(s); 0 affect the frontend.
```

Report: `output/closeout_no_drift/drift_report.md` — no renames, no patch.

### 1b. Rollback — PASS (paste)

```
Applying broken patch to temp copy...
applied: False
temp_dir after rollback: None
validation.passed: False
  [npm test --if-present] passed=False rc=1
  stderr: Error: intentional bad patch
Original file unchanged: True
```

Temp directory is deleted (`None`); source tree untouched.

### 1c. Generic rename — PASS

From `fixtures/diffs/created_at_rename.diff` (detector code unchanged):

```
created_at -> createdAt  file=schemas/event.py
EventList.js:2  const when = event.created_at;
```

---

## Closeout — Task 2 expanded semantic eval (n=35 commits)

**Repos:** PostHog + Appwrite backend only (already cloned).  
**Suggested pairs for approval (not cloned):** meilisearch/meilisearch + meilisearch-js; parse-community/parse-server + Parse-SDK-JS.

**Run:** `eval/run_semantic_expanded.py` with contract-surface filter + live LLM → `eval/semantic_expanded.json`

| Metric | Value |
|--------|-------|
| Commits evaluated | **35** |
| Pre-filtered (no LLM) | **17** (49%) |
| LLM calls | **18** |
| Total flags | **56** |
| Manual **FP rate** | **48.2%** (27/56) |
| Auto-act @0.75 precision | **71.4%** (20/28) |

### BEFORE vs AFTER (note sample sizes — not directly comparable)

| Sample | Filter | n commits | LLM calls | n flags | FP rate | Auto-act precision |
|--------|--------|-----------|-----------|---------|---------|-------------------|
| Baseline | None | 10 | 10 | 15 | **60%** | **57%** (4/7) |
| Small | Contract-surface | 10 | 2 | 5 | **20%** | **100%** (2/2) |
| **Expanded** | Contract-surface | **35** | **18** | **56** | **48%** | **71%** (20/28) |

**Honest read:** The **20% FP on n=5 was too optimistic.** On a larger sample, internal telemetry in realtime/Http files (`updateStats`, `connectionsTotal`, chunk upload plumbing) still reaches the LLM. PostHog OpenAPI/schema commits contribute many legitimate TPs but also doc-only FPs. **Auto-act at 0.75 is still not production-safe** (71% precision, n=28).

Labels: `eval/semantic_expanded_labels.json` (manual per-flag review).

---

## Closeout — Task 3 presentation

- **README.md** — problem, 4-layer architecture, results table, limitations
- **scripts/demo.sh** — 5-beat fixture demo using cached semantic JSON (no live API)

---

## Files produced

| File | Purpose |
|------|---------|
| `tests/sanity_checks.py` | Part 1 automated proofs |
| `output/sanity_no_drift/drift_report.md` | No-drift CLI output |
| `eval/metrics.json` | Raw eval (see caveats above) |
| `eval/run_eval_rigorous.py` | TP/FP/FN harness (needs ground-truth fix) |
| `drift/contract_surface.py` | Deterministic pre-filter before semantic LLM |
| `eval/semantic_live.json` | Live semantic eval before filter (10 candidates, 15 flags) |
| `eval/semantic_live_filtered.json` | Same 10 commits after filter (2 LLM calls, 5 flags) |
| `eval/semantic_expanded.json` | 35-commit expanded eval (56 flags) |
| `eval/semantic_expanded_labels.json` | Manual TP/FP labels |
| `README.md` | One-page project overview |
| `scripts/demo.sh` | 5-beat screen-recordable demo |

---

## Recommended fixes before claiming eval credibility

1. **Independent ground truth** — manual labels or OpenAPI/schema diff as source of truth, not the same grep.
2. **API-path filter** — only parse diffs in `schema/`, `openapi`, `proto`, `types/`, serializers.
3. **Token denylist** — drop `id`, `name`, `type`, `value`, `time`, `data`, etc. unless paired rename in same hunk.
4. **Require rename pairs** — ignore unpaired removals for cross-repo alerting (or score separately).
5. **Consumer confidence** — rank grep hits; ignore files with >N matches or matches in `node_modules`, `*.lock`.
6. **Monorepo mode** — single clone, backend path + frontend path prefixes.
7. **Semantic eval** — expanded n=56: **48% FP**, **71% auto-act precision**; pre-filter saves ~49% of LLM calls on n=35 commits.

---

## Verdict

The detector is a **credible prototype** for literal quoted-key renames on fixtures and for **surfacing OpenAPI/schema semantic changes** when the contract-surface filter passes hunks to the LLM. It is **not production-ready**: rename grep is noisy, eval harness TP/FP is circular, semantic FP rate is ~48% on n=56, and file-level filtering cannot suppress telemetry hunks inside API handler files.

> "Contract-surface pre-filter cut LLM calls from 10→2 on a 10-commit sample and blocked all PostHog monorepo-frontend diffs — but on 35 commits and 56 flags, manual FP rate is still ~48%, and auto-act precision is 71% (n=28). The small-sample 20% FP figure was not stable."
