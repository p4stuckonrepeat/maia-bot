# Profile-first local verification

Baseline: `two-profile-calibration` at `000258153aa47b7f63f8ba9861e3caaa0ed33429`.
Python 3.12, Stockfish 17.1, the pinned Maia-3 runtime and both hash-verified
player releases. The new selector was tested through its CLI, UCI subprocess
and opt-in FastAPI route. All 37 targeted tests passed, including out-of-book
inference with both real checkpoints, opening state isolation, and a real
forced-mate fallback. The installed userscript and Fly app were not tested.

## Historical diagnostic

Both selectors used the same FENs and the same respective Maia checkpoints.
Baseline: the legacy deterministic Tal 2720 / Hikaru 3200 selector. New:
profile-first deterministic selection with its default budgets. Search budgets
differ between the two selectors, so this is not an isolated coefficient test.

| Reference sample | Metric | Legacy | Profile-first |
| --- | --- | ---: | ---: |
| 21 Tal stress positions | Tal exact match | 1 | 3 |
| 21 Tal stress positions | Profiles chose different moves | 8 | 8 |
| 24 Hikaru positions | Hikaru exact match | 13 | 13 |
| 24 Hikaru positions | Profiles chose different moves | 11 | 7 |

- Tal uses all 21 rows labeled validation in the repository's exposed
  `tal/fidelity-100.json`. This is a deliberately difficult sacrifice panel,
  not fresh held-out games. Raw Tal Maia matched 4/21.
- Hikaru uses 24 unique positions from 12 completed standard games from his
  [December 2026 public archive](https://api.chess.com/pub/player/hikaru/games/2026/12/pgn),
  after the [checkpoint release](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/hikaru-model).
  Filtered to base clocks of 180–900 seconds and sampled with the audit
  panel's defaults of seed 42 and minimum ply 16. Raw Hikaru Maia matched
  14/24; Tal's new selector matched 17/24 on the same positions. This is a
  small sample, not proof either model fits the named player better.
- All 90 new selections were legal. One was labeled `engine_guard` because
  none of the searched Hikaru candidates passed the quality bound.
- On the Hikaru sample, median warmed local time was 701 ms including
  inference (568 ms median) and Stockfish review (126 ms median). This is
  machine-specific and does not establish bullet suitability.

The new ordering gives Maia the choice among candidates that pass the guard
and removes the shared-book bug, but these samples do not demonstrate better
overall player fidelity or more consistently distinct output. Keep the
selector in private practice until larger independent tests support a
rollout. Do not tune on these same positions and call them unseen.
