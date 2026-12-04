#!/usr/bin/env bash
# Complete Phase 2/3/4 browser regression against a NEW isolated DB and fake LLM.
set -euo pipefail
LUCKY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$LUCKY_ROOT"
LUCKY_PYTHON="${LUCKY_PYTHON:-$LUCKY_ROOT/.venv/bin/python}"
export PATH="$LUCKY_ROOT/.tools/npm/node_modules/.bin:$LUCKY_ROOT/.tools/node-v22.23.3-linux-x64/bin:$PATH"
LUCKY_TEST_BACKEND_PORT="${LUCKY_TEST_BACKEND_PORT:-18013}"
LUCKY_TEST_FRONTEND_PORT="${LUCKY_TEST_FRONTEND_PORT:-5176}"
LUCKY_TEST_PHASE="${LUCKY_TEST_PHASE:-phase4}"
[[ "$LUCKY_TEST_PHASE" == phase3 || "$LUCKY_TEST_PHASE" == phase4 || "$LUCKY_TEST_PHASE" == phase5a || "$LUCKY_TEST_PHASE" == r0r1b ]]
export LUCKY_ARTIFACT_DIR="${LUCKY_ARTIFACT_DIR:-$LUCKY_ROOT/artifacts/$LUCKY_TEST_PHASE}"
mkdir -p "$LUCKY_ARTIFACT_DIR"
LUCKY_RUN_DIR="$(mktemp -d "$LUCKY_ARTIFACT_DIR/run-XXXXXXXX")"
"$LUCKY_PYTHON" - "$LUCKY_TEST_BACKEND_PORT" "$LUCKY_TEST_FRONTEND_PORT" <<'PY'
import socket,sys
for port in sys.argv[1:]:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(('127.0.0.1',int(port)))
PY
if [[ "$LUCKY_TEST_PHASE" == phase5a || "$LUCKY_TEST_PHASE" == r0r1b ]]; then
  LUCKY_INDEX_COPY="$LUCKY_RUN_DIR/knowledge"
  cp -a "$LUCKY_ROOT/data/knowledge/health-v1-20261015" "$LUCKY_INDEX_COPY"
  export LUCKY_RAG_INDEX_DIR="$LUCKY_INDEX_COPY"
fi
LUCKY_BACKEND_PID=''
LUCKY_FRONTEND_PID=''
cleanup() {
    if [[ -n "$LUCKY_FRONTEND_PID" ]]; then kill "$LUCKY_FRONTEND_PID" 2>/dev/null || true; fi
    if [[ -n "$LUCKY_BACKEND_PID" ]]; then kill "$LUCKY_BACKEND_PID" 2>/dev/null || true; fi
    wait 2>/dev/null || true
}
trap cleanup EXIT
DEEPSEEK_API_KEY='' LUCKY_SYNTHETIC=1 LUCKY_DB_PATH="$LUCKY_RUN_DIR/browser.db" "$LUCKY_PYTHON" -m uvicorn browser_app:app --app-dir tests --host 127.0.0.1 --port "$LUCKY_TEST_BACKEND_PORT" --no-access-log > "$LUCKY_RUN_DIR/backend.log" 2>&1 &
LUCKY_BACKEND_PID=$!
(cd frontend; exec env LUCKY_API_TARGET="http://127.0.0.1:$LUCKY_TEST_BACKEND_PORT" node node_modules/vite/bin/vite.js --host 127.0.0.1 --port "$LUCKY_TEST_FRONTEND_PORT" --strictPort) > "$LUCKY_RUN_DIR/frontend.log" 2>&1 &
LUCKY_FRONTEND_PID=$!
export LUCKY_TEST_URL="http://127.0.0.1:$LUCKY_TEST_FRONTEND_PORT"
"$LUCKY_PYTHON" - "$LUCKY_TEST_URL" <<'PY'
import sys,time,urllib.request,json
for attempt in range(100):
    try:
        with urllib.request.urlopen(sys.argv[1]+'/api/healthcheck',timeout=1) as r:
            assert json.load(r)['model']=='fake-provider-browser'
        break
    except Exception:
        if attempt==99:raise
        time.sleep(.1)
PY
cd frontend
npx playwright test --config "playwright.$LUCKY_TEST_PHASE.config.ts"
printf 'Isolated test data and server logs: %s\n' "$LUCKY_RUN_DIR"
