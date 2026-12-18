# Maia-only Fly deployment

The production image runs `profiles.fly_native:app` and does not install
Stockfish. Both player models are verified through actual inference before
readiness. Use the existing Move Key. The old request format and selector
label still work in Hiraku; the truth fields identify the running backend:
`backend_selector: maia-native-v1`, `uses_stockfish: false`, and
`search_calls: 0`. There is no engine fallback, centipawn evaluation, or
session-based weakening. The direct legacy client sends FEN only.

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
userscript's request/response format, CORS, and zero engine calls.
