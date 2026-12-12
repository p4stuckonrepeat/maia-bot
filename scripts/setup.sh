#!/bin/bash
set -e
cd "$(dirname "$0")/.."
echo "=== Building Docker image ==="
docker build -f profiles/Dockerfile -t chess-hiraku .
echo ""
echo "=== BUILD OK ==="
echo "Next: bash scripts/run.sh"
