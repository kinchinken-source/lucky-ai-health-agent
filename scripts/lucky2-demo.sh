#!/usr/bin/env bash
# Local-only isolated demo. Never reads the API key or reuses the product database.
set -euo pipefail
LUCKY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$LUCKY_ROOT"
export PATH="$LUCKY_ROOT/.tools/node-v22.23.3-linux-x64/bin:$PATH"
export LUCKY_DEMO_DIR="${LUCKY_DEMO_DIR:-$LUCKY_ROOT/artifacts/lucky2/demo}"
export DEEPSEEK_API_KEY='' OPENAI_API_KEY='' LANGSMITH_TRACING=false
"$LUCKY_ROOT/.venv-2/bin/python" - <<'PY'
import socket
for port in (18021,5180):
    with socket.socket() as s:s.bind(('127.0.0.1',port))
PY
LUCKY_BACKEND_PID=''
LUCKY_FRONTEND_PID=''
cleanup() {
    if [[ -n "$LUCKY_FRONTEND_PID" ]]; then kill "$LUCKY_FRONTEND_PID" 2>/dev/null || true; fi
    if [[ -n "$LUCKY_BACKEND_PID" ]]; then kill "$LUCKY_BACKEND_PID" 2>/dev/null || true; fi
    wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM
.venv-2/bin/python -m uvicorn backend.planning.demo:app --host 127.0.0.1 --port 18021 --no-access-log &
LUCKY_BACKEND_PID=$!
(cd frontend; exec env LUCKY_API_TARGET=http://127.0.0.1:18021 node node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5180 --strictPort) &
LUCKY_FRONTEND_PID=$!
printf 'Lucky 2.0 isolated demo: http://127.0.0.1:5180 (synthetic, no LLM charges)\n'
wait -n "$LUCKY_BACKEND_PID" "$LUCKY_FRONTEND_PID"
