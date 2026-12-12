#!/bin/bash
set -e
cd "$(dirname "$0")/.."
if [ -z "$MOVE_KEY" ]; then
  echo "ERROR: MOVE_KEY not set"
  echo "Run: export MOVE_KEY=mykey12345"
  exit 1
fi
docker rm -f hiraku 2>/dev/null || true
echo "=== Starting server ==="
docker run -d --name hiraku \
  -e POSTURE=rated-target \
  -e PONDER=1 \
  -e MOVE_KEY="$MOVE_KEY" \
  -p 8080:8080 \
  chess-hiraku
echo ""
echo "=== RUN OK ==="
echo "Server on port 8080"
echo "Check: docker logs hiraku"
