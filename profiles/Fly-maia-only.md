# Maia-only Fly deployment

The production image runs `profiles.fly_native:app` and does not install
Stockfish. Both player models are verified through actual inference before
readiness. Use the existing Move Key. The old request format and selector
label still work in Hiraku; the truth fields identify the running backend:
`backend_selector: maia-native-v1`, `uses_stockfish: false`, and
`search_calls: 0`. There is no engine fallback, centipawn evaluation, or
session-based weakening. A legacy client can still send FEN only.

`/health` advertises `history_max_plies: 7`. A practice client can send
`history: {"root_fen": "...", "moves": ["e2e4", "e7e5"]}` to `/move`
or `/precompute` when it has observed a verified consecutive sequence.
The API replays it, checks the complete final FEN, and echoes
`history_plies`. Never reconstruct guessed moves after a missed transition.
The same checkpoint uses the actual recent positions instead of repeating
the current board. Raw still uses one checkpoint call.

By default the hosted compatibility route draws from the selected
player's own Maia shortlist in one inference. An explicit `mode: signature`
may use both players' Maia models, without engine vetting. Neither mode
injects made-up mistakes or promises exact player fidelity.

Allowed browser origins are the two Chess.com hosts. The userscript
itself remains limited to the computer game route. The machine retains
the existing auto-start/auto-stop behavior and memory configuration.
Opening Settings can start a cold machine; the fast path only applies
after the models are resident.

The existing GitHub Actions workflow deploys a `profiles/fly.toml` change
on `two-profile-calibration`, provided `PROFILES_DEPLOY=yes`. Its
authenticated smoke verifies the actual revision, both model IDs, the
userscript's request/response format (FEN-only and seven verified plies),
CORS, and zero engine calls.

Use `python -m profiles.ab_history --help` for the offline paired PGN audit:
it compares identical decisions with and without observed history and checks
both player models on both players' games. Model training overlap limits
historical fidelity claims. Timings are local, not Fly or iPhone latency.
