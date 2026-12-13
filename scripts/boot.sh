#!/bin/bash
set -e
cd "$(dirname "$0")/.."

echo "=== Codespace boot: chess-hiraku demo ==="
git pull --ff-only || true

if ! docker image inspect chess-hiraku >/dev/null 2>&1; then
  echo "=== Image chess-hiraku not found — building (first time ~15 min) ==="
  bash scripts/setup.sh
else
  echo "=== Image chess-hiraku already present ==="
fi

bash scripts/go.sh

# Best-effort: make port 8081 public so the URL works without manual Ports tab action
if command -v gh >/dev/null 2>&1 && [ -n "${CODESPACE_NAME:-}" ]; then
  echo "=== Making port 8081 public ==="
  gh codespace ports visibility 8081:public -c "$CODESPACE_NAME" 2>/dev/null || \
  gh codespace ports visibility 8081:public 2>/dev/null || \
  echo "(Could not auto-set visibility; check Ports tab and set 8081 to Public)"
fi
