# Tal v6 analysis consistency — independent release gate

## Source inspection
The inspected `live-tal-v6-api` branch uses Maia3-79M with the published Tal v2 checkpoint, rather than the ChessDS 150M depth-8/rank-8 research adapter used by the outcome-refinement pilot. Deployment identity is not yet verified.

In `tal/v6_api.py`, `predict_one` delegates non-book choices to `style_pick`, which uses a fresh `random.random()` draw over style-weighted legal candidates. This is sufficient to explain variable outputs on identical input in that implementation; it is not proof of the specific reported blunder. `bot/engine.py` reconstructs UCI history from the supplied board stack. A FEN-only request therefore lacks the move history used by a completed-game replay. Both differences must be investigated independently.

## Offline completed-game regression requirements
- Use pinned checkpoint, configuration, and completed PGN fixtures only.
- Record exact initial FEN, complete prefix, current ply, native history, and legal support.
- Revisit each fixed prefix after moving backward and forward through the completed record; compare repeated cold evaluations and shuffled traversal orders.
- Require identical primary recommendations for identical inputs and report any distribution drift. Do not equate identical visible piece placement with identical histories or repetition state.
- Compare FEN-only inputs separately rather than silently mixing them with full-history inputs.
- Keep alternatives distinct from the primary analysis recommendation. Reproducibility does not establish chess quality; assess tactical errors and historical sacrifice/compensation on separate held-out fixtures.
- Do not use any live games or external gameplay integration in this audit.
- Preserve the running deployment. No change to serving code or published model is authorized by this research note.

## Status
Code inspection complete; specific failing PGN and deployed checkpoint identity are not available. No live reproduction or fix is claimed.
