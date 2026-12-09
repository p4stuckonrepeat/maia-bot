# Tal v10 behavior benchmark and opening fix

The default Rapid selector matched 77/120 recorded Tal moves (64.2%) on 20 historical games. The native policy matched 76/120 (63.3%). This one-move difference is inconclusive; neural settings and weights were retained. This is a historical-style audit, not a human/not-human classifier or a platform-detection test.

| Measure | v10 Rapid | Native policy |
|---|---:|---:|
| Recorded move matches | 77/120 | 76/120 |
| Three consecutive own decisions | 19/80 | 17/80 |
| Five consecutive own decisions | 4/40 | 3/40 |
| Mean move NLL (lower is better) | 1.09632 | 1.10622 |

The v10 match-rate game-bootstrap interval is 56.7–71.7%. The paired current-minus-native interval is [-0.03333333333333333, 0.05]. These intervals cluster by game, not by independent ply. Overlapping sequence windows are not independent games.

## Protocol

The fixed sample has 20 games (10 per screen/qualification role), five per color in each role, and six consecutive own decisions per game after ply 30. First-24-ply opening groups cannot cross roles. It includes 7 Tal wins, 10 draws and 3 Tal losses. Games use the original game-hash test partition, which has prior research exposure; neither archive nor neural pretraining can be certified unseen. Current v10 is evaluated in recorded, teacher-forced contexts with full history. No runtime book moves occur in this post-opening sample. Rapid uses the actual wallclock and board budgets, so depth may vary with hardware/load. Checkpoint and source hashes are in the manifest.

## What was fixed

The previous local client lacked a game seed. It therefore chose c4 in every one of 4,096 simulated fresh starting contexts, despite c4 accounting for only 11.8% of the book’s observed Tal starts. The old count^0.75 weighting also flattened the recorded repertoire and excluded some genuine rare alternatives.

The client now creates a random repertoire seed once per game context, passes it through to the API, and reuses it when revisiting positions. Known numeric game IDs retain their seed in session storage. If no stable ID is exposed, the fallback is stable within that board/page context; an anonymous reused board cannot always be distinguished from analysis navigation. The seed contains no page or player identifier. Unseeded review remains deterministic. Positive legal book counts are now sampled in their recorded proportions, without invented errors or arbitrary aggression.

| First move | Observed Tal book | Updated simulated selections |
|---|---:|---:|
| c2c4 | 11.76% | 12.21% |
| d2d4 | 13.06% | 13.35% |
| e2e4 | 61.07% | 60.16% |
| g1f3 | 13.63% | 13.62% |
| g2g3 | 0.49% | 0.66% |

The 4,096 seeds per audited position are simulations, not played games. Marginal opening-frequency distance falls from 0.8824 to 0.0092 at the initial position; all five audited positions are within 0.011 of their book frequencies in total variation. This is calibration to the same pinned opening book, not out-of-book generalization. Client/server choices and legal moves are checked on 1,224 fixtures. Same game + same history remains stable; mode switching does not redraw the opening.

## Neural behavior findings

Search changed 10 native choices: four changes matched Tal where native did not, three lost an existing exact match, and three matched neither. A weaker correction of 1.0 produced two extra screen matches but two fewer qualification matches on a reused-horizon diagnostic. There is no consistent evidence to promote it. The bounded search coefficient remains 2.5. The previously rejected feature residual remains disabled. No random bad moves or response delays were added.

On these contexts, Tal’s material-exposure proxy occurs in 16/120 actual moves versus 18/120 v10 choices. Immediate quiet king-pressure growth occurs in only two actual moves and one v10 choice—far too few to validate quiet-preparation quality. These geometric proxies do not establish sound sacrifices, sustained compensation or a coherent attacking plan. One reviewed miss was a quiet Ng4 pressure move where v10 preferred Kg2. A single miss is not enough to justify an aggression bonus or a hard-coded exception.

## Standalone games

Six games use Najdorf, closed Ruy Lopez and French Advance starts in both colors, Blitz budgets, and a 100-ply cap against greedy native DSC-150M. Outcomes for v10: {'win': 2, 'draw': 2, 'capped': 2}. All six PGNs replay legally. Capped games are unfinished, not draws. The simulator ends on a legally available draw claim, including a claim by an announced next move; it does not measure a model’s decision to offer or claim a draw.

| Opening | Tal color | Result | Termination | Own immediate reversals |
|---|---|---|---|---:|
| sicilian_najdorf | white | 1-0 | CHECKMATE | 1 |
| sicilian_najdorf | black | 1/2-1/2 | THREEFOLD_REPETITION | 3 |
| ruy_lopez_closed | white | 1-0 | CHECKMATE | 1 |
| ruy_lopez_closed | black | 1/2-1/2 | THREEFOLD_REPETITION | 2 |
| french_advance | white | * | ply_cap | 0 |
| french_advance | black | * | ply_cap | 2 |

A reversal or repetition can be sound human chess; the counts alone are not bot signatures. The opponent is the same frozen foundation, not a calibrated human rating anchor. Six games cannot establish Elo, grandmaster strength or stylistic authenticity. No Stockfish participates in either player’s decisions.

## Reproduce

Run `research.v10.behavior_benchmark` with the pinned Tal ZIP and DSC checkpoint (historical phase, then `--phase arena`), `research.v10.repertoire_audit`, and `research.v10.finish_behavior`. Raw historical decisions are published in eight ordered JSONL shards, and standalone decisions are split by opening/color. `INDEX.json` records evidence hashes.

The next meaningful improvements require a larger genuinely fresh qualification corpus with verified quiet preparation, compensation and negative examples, and sequence-level training/evaluation. This package does not claim exact Tal imitation or undetectability.
