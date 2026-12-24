# Practice calibration

Compared with local release 6936219. Both player networks, books, search budgets, candidate cutoffs, resignation rules and time model files are unchanged. No model training or paid compute. Changes only affect sampling from existing candidates and delays.

## What changed

- In the first 20 plies of a known line, reduce Stockfish's penalty by 65% on the first 2.5 percentage points of estimated winning chance lost. The remaining gap gets the full penalty. Moves removed by the original cutoff stay excluded. This is a conservative compromise between repertoire fidelity and tactical safety.
- After ply 20 Tal favors moves increasing control around the opposing king by a factor of 1.60 instead of 1.15 when within 2.5 points of the strongest candidate. Opening delays drop 25% on lines seen at least three times and 15% otherwise, excluding forced replies and recaptures.
- Caruana's nonopening delays compress above 2.45 seconds instead of 2 seconds at 60+0 with at least 15 seconds left. Below that clock the compression still starts at one second. Remove the flat spot near three seconds and reduce the time-pressure bonus from 7% to 4%. Keep the clock safety cap.

All numerical settings are engineering choices from replay comparisons. The archives come from [PGN Mentor](https://www.pgnmentor.com/players/Tal.zip) and [Caruana's public Chess.com games](https://api.chess.com/pub/player/fabianocaruana/games/archives). The reported subsets overlap across tests and were used in earlier development. The six-board check uses different games from the 40 games per player used for initial calibration. None of these comparisons is a blind trial.

## Fixed positions

32 games per player, six sampled decisions per game. Seed 91, recorded positions and clocks, real continuation after each choice. Tal has no clock labels and uses full clocks for this check. Mean loss is positive winning chance lost in percentage points, judged with Stockfish 18 at 6,000 nodes per root search. Large errors cost at least ten points. Attack measures an increase in attacked squares next to the opposing king.

| Player, source | Sampled move match | Loss | Large errors | Attack | Detector accuracy | AUC |
|---|---:|---:|---:|---:|---:|---:|
| Tal, real | — | 1.065 | 1.04% | 16.15% | — | — |
| Tal, previous | 58.85% | 1.151 | 1.56% | 14.58% | 56.25% | .508 |
| Tal, calibrated | 59.38% | 1.135 | 1.56% | 15.10% | 53.13% | .508 |
| Caruana, real | — | 2.543 | 4.69% | 9.38% | — | — |
| Caruana, previous | 44.79% | 2.217 | 4.17% | 8.85% | 59.38% | .543 |
| Caruana, calibrated | 45.83% | 2.251 | 4.17% | 8.85% | 59.38% | .529 |

Tal matched one more move and Caruana two more. Caruana's mean error increased slightly toward the human figure. Tal checked more often (7.81% to 8.33% against 5.73% real). No new Elo match or raw network accuracy test. The changes do not demonstrate equal strength. The paired diagnostic uses five grouped folds with standardized logistic regression and keeps each bot and human game together. Features cover tactical choices, errors, and bullet timing. It does not assess complete-game plans or resignations. A fooled classifier does not prove a person would be fooled.

## Opening and timing checks

Opening probabilities were scored on held-out book hits across the archives using the multiclass Brier score (lower is better). One candidate distribution was cached per move history with a normal clock. The comparison uses the same eligible moves and scores before and after the book correction, isolating the correction from subsequent style bonuses. This is a probability check, not an opening strength test.

| Player | Decisions | Previous | Calibrated |
|---|---:|---:|---:|
| Tal | 1,760 | .37584 | .36603 |
| Caruana | 1,233 | .55588 | .54453 |

Timing uses 30 paired draws per position, carrying pace within each game on fixed archived features. No network or browser overhead. The 138 rapid decisions are from **four Caruana rapid games**, a proxy for Tal. Bullet has 2,563 decisions in 55 Caruana games. The bullet curve was adjusted after reviewing the aggregate checks, so these results are exploratory.

| Timing | Human or proxy | Previous | Calibrated |
|---|---:|---:|---:|
| Rapid opening median | 1.100 s | 2.053 s | 1.735 s |
| Rapid opening mean | 2.872 s | 3.643 s | 3.086 s |
| Rapid overall median | 3.950 s | 3.994 s | 3.862 s |
| Rapid overall mean | 8.623 s | 8.227 s | 8.082 s |
| Bullet overall median | .700 s | .686 s | .684 s |
| Bullet over 3 s | 3.20% | 2.01% | 3.33% |
| Bullet mean below 15 s | .492 s | .505 s | .495 s |
| Bullet median below 15 s | .400 s | .341 s | .333 s |

Opening timing improved at the expense of a slightly worse overall rapid mean and median. Bullet pressure mean improved but its median moved slightly farther from the player.

## Recheck

From the directory containing this file, with runtime dependencies and scikit-learn installed, run `python src/calibration_report.py`. The report replays stored probability and timing features and scores the frozen old and new decisions in `analysis/calibration`. It does not regenerate the games or call an engine. Run `python src/test_calibration.py` for the runtime rule checks.
