#!/bin/bash
set -e
NAME=chess-hiraku-demo
PORT=8081
KEY=demo-key-2026

docker rm -f "$NAME" 2>/dev/null || true

echo "=== Starting $NAME on port $PORT ==="
docker run -d --name "$NAME" \
  -e POSTURE=demo \
  -e PONDER=1 \
  -e MOVE_KEY="$KEY" \
  -p ${PORT}:8080 \
  chess-hiraku

echo "=== Waiting for model load (max 180s) ==="
READY=0
for i in $(seq 1 180); do
  H=$(curl -sS --max-time 2 "http://localhost:${PORT}/health" 2>/dev/null || true)
  if echo "$H" | grep -qE '"loaded"[[:space:]]*:[[:space:]]*"(hiraku|tal)"'; then
    READY=1
    break
  fi
  # trigger load if server is up but model not yet loaded
  if echo "$H" | grep -q '"ok"[[:space:]]*:[[:space:]]*true'; then
    curl -sS --max-time 30 -X POST "http://localhost:${PORT}/precompute" \
      -H "Content-Type: application/json" \
      -H "X-Move-Key: $KEY" \
      -d '{"fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","personality":"hiraku","target_elo":3200}' \
      >/dev/null 2>&1 || true
  fi
  sleep 1
done

if [ "$READY" -ne 1 ]; then
  echo "FAILED"
  docker logs --tail 30 "$NAME" 2>&1 || true
  exit 1
fi

echo "READY"
echo "$H"

echo "=== Test /move ==="
curl -sS -X POST "http://localhost:${PORT}/move" \
  -H "Content-Type: application/json" \
  -H "X-Move-Key: $KEY" \
  -d '{"fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","personality":"hiraku","target_elo":3200}'
echo ""

echo "=== Public URL ==="
echo "https://${CODESPACE_NAME}-8081.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
