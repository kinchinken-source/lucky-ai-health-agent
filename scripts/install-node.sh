#!/usr/bin/env bash
# Optional project-local Node installer for Linux x86_64; no sudo/system changes.
set -euo pipefail
LUCKY_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ "$(uname -m)" = x86_64 ] || { echo 'Use an official Node build for your architecture.'; exit 1; }
mkdir -p "$LUCKY_ROOT/.tools"
cd "$LUCKY_ROOT/.tools"
archive=node-v22.23.3-linux-x64.tar.xz
if [ -x node-v22.23.3-linux-x64/bin/node ]; then exit 0; fi
curl -fsSL --max-time 120 "https://nodejs.org/dist/v22.23.3/$archive" -o "$archive"
curl -fsSL --max-time 30 https://nodejs.org/dist/v22.23.3/SHASUMS256.txt -o node-checksums.txt
awk -v file="$archive" '$2 == file' node-checksums.txt | sha256sum -c -
tar -xf "$archive"
