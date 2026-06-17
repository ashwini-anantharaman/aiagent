#!/usr/bin/env bash
# Start API + Vite dev server for the drift detector UI.
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=.

if [[ ! -d web/ui/node_modules ]]; then
  echo "Installing UI dependencies…"
  (cd web/ui && npm install)
fi

echo "API:  http://127.0.0.1:8765"
echo "UI:   http://127.0.0.1:5173"
python3 -m uvicorn web.server:app --host 127.0.0.1 --port 8765 --reload &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
(cd web/ui && npm run dev)
