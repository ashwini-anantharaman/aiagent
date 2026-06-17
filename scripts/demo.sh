#!/usr/bin/env bash
# 5-beat cross-repo drift demo — uses fixtures + cached semantic JSON (no live API).
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=.

banner() { echo; echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"; echo "  $1"; echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"; echo; }

banner "BEAT 1 — Working app (frontend reads backend field)"
echo "Backend sends: uid + name (fixtures/backend/api.py)"
echo "Frontend still expects: user_id (fixtures/frontend/ProfileCard.js)"
node -e "
const { mountProfile } = require('./fixtures/frontend/ProfileCard');
const el = { textContent: '' };
const view = mountProfile(el, { uid: 'u-42', name: 'Ada Lovelace' });
console.log('Rendered label:', el.textContent);
console.log('(uid present but user_id missing → broken display)');
"

banner "BEAT 2 — Innocent backend change"
echo "Backend commit renamed user_id → uid. Backend tests still pass."
git -C fixtures/backend log -2 --oneline
echo
git -C fixtures/backend show HEAD --stat | head -6

banner "BEAT 3 — Silent break on frontend"
echo "Frontend unchanged — still reads data.user_id"
grep -n "user_id" fixtures/frontend/ProfileCard.js || true

banner "BEAT 4 — Detection (deterministic Layer 1)"
PYTHONPATH=. python3 -m drift.cli \
  --backend fixtures/backend \
  --frontend fixtures/frontend \
  --output-dir output/demo \
  --semantic --semantic-cache fixtures/semantic_cache.json
echo
grep -A6 "Deterministic renames" output/demo/drift_report.md || true

banner "BEAT 5 — Reviewable fix + validation"
PYTHONPATH=. python3 -m drift.cli \
  --backend fixtures/backend \
  --frontend fixtures/frontend \
  --patch \
  --output-dir output/demo_patch
echo
grep -A20 "Proposed patch" output/demo_patch/drift_report.md | head -22
echo
echo "After fix (patched logic applied in-memory):"
node -e "
function renderUser(data) {
  const id = data.uid;
  const name = data.name;
  return { id, name, label: name + ' (' + id + ')' };
}
const view = renderUser({ uid: 'u-42', name: 'Ada Lovelace' });
console.log('Fixed label:', view.label);
"

banner "DONE — demo complete (no live OpenAI calls)"
