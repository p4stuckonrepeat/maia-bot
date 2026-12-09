# Tal v7 experimental preview

This is a distinct, unqualified DSC-150M six-ply research preview, not the
previous archived v7 investigation or a promoted model. Uses the corrected
bounded continuation implementation from a36a86a0a56f0fd603aaf100d540e6d19a717694.
Model weights unchanged. Fixed three root candidates and two defender replies;
native neural continuations only; no Stockfish, no book, no aggression weighting.
The six-ply benchmarks are incomplete at registration.

Same temporary GitHub Actions + Cloudflare quick tunnel deployment pattern as v6.
The existing TAL_API_KEY secret must be at least 16 characters. The workflow
verifies the exact model hashes, runs HTTP regression tests, then checks actual
authenticated local gameplay and completed review before exposing a URL. A
successful public health check publishes the URL as the commit status
tal-v7-experimental-practice-url. The tunnel is temporary (three-hour serving
step); it is not the previous v6 URL or a permanent hosting service.

Supported: GET /health, /healthz, /readyz; POST /practice/new and
/practice/move; POST /session, POST /session/{session_id}/move,
GET /session/{session_id}; POST /review or /analyze with a completed PGN.
Review returns aggregate match statistics only. Fixed native conditioning:
advanced is the only supported strength value, not a calibrated Elo.
Practice games begin at the standard starting position and are stored
in server memory. No position import, GET /analyze, /study, CORS or
live-game move recommendation interface. No existing API, deployment,
benchmark, model file or original weights modified.
