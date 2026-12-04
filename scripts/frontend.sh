#!/usr/bin/env bash
set -euo pipefail
LUCKY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ -d "$LUCKY_ROOT/.tools/node-v22.23.3-linux-x64/bin" ]; then
  export PATH="$LUCKY_ROOT/.tools/node-v22.23.3-linux-x64/bin:$PATH"
fi
if [ -d "$LUCKY_ROOT/.tools/npm/node_modules/.bin" ]; then
  export PATH="$LUCKY_ROOT/.tools/npm/node_modules/.bin:$PATH"
fi
cd "$LUCKY_ROOT/frontend"
exec npm run dev
