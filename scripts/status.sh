#!/bin/bash
docker ps --filter 'name=chess-hiraku' && echo "---" && curl -sS http://localhost:8081/health
