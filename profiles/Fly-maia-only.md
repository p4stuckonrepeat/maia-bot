# Stockfish-free Fly practice deployment

This branch's production container runs `profiles.dsc_native:app` with
one pinned ChessDS DSC-23M checkpoint. It installs no Stockfish, loads no
Maia checkpoints, and uses one neural forward per uncached move. The existing
Move Key still authenticates requests. The response identifies the backend:
`backend_selector: chessds-dsc-v1`, `model: dsc-23m`,
`uses_stockfish: false`, and `search_calls: 0`.

Tal and Hikaru have separate historical opening counts, filtered and blended
only when the board and available evidence match. Off book they share DSC's
general policy; this release does not have separately trained DSC personalities.
Legacy request names are compatibility tags, not an engine or rating claim.

An updated iPhone client is required for this backend; older userscripts
deliberately reject a provider/model change. The new script negotiates both
old and new servers and stays limited to Chess.com Play Bots. It never clicks
the site or submits a move. Its saved red arrow persists until manually
played, cleared, or reset. A regular queued arrow is confirmed against the
actual reply and the current position's recommendation shortlist.

The API accepts the legacy FEN-only shape and optional
`history: {"root_fen": "...", "moves": ["e2e4", "e7e5"]}` (up to seven).
The server verifies legal replay and full final FEN equality. It echoes
`history_plies`. `time_control` is `bullet` or `rapid`. `candidates`
is the same legal shortlist used for sampling; it requires no extra forward.

GitHub Actions deploys `profiles/fly.toml` changes on
`two-profile-calibration`, subject to `PROFILES_DEPLOY=yes`. Its
authenticated post-deploy smoke checks the actual revision, CORS, both
profiles, the full history contract, valid candidates, and zero engine calls.
One Torch thread is configured; the machine size, region, minimum count and
autostop were left unchanged. Shipping notices: [DSC-NOTICES.md](../DSC-NOTICES.md).

Local API benchmark from repository root with weights installed and
`DSC_MODEL_DIR` set: `python -m profiles.bench_dsc_http --threads 1`.
It measures in-process HTTP handling, not network or iPhone rendering.
