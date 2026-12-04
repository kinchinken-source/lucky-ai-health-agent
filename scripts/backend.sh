#!/usr/bin/env bash
set -euo pipefail
LUCKY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$LUCKY_ROOT"
exec "$LUCKY_ROOT/.venv/bin/python" -m uvicorn backend.main:app --host 127.0.0.1 --port "${LUCKY_PORT:-18010}" --no-access-log
