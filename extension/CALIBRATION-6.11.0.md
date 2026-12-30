# Chrome and Edge 6.11.0 calibration

The new package requests `chrome-ideas-1` for Chess.com Play Bots moves and automatic previews. The server keeps v59 as the base for both profiles. Other packages and the hosted boards keep their existing behavior.

## Where the old favorite was too dominant

In historical positions with several legal moves, no check to answer and more than 70% probability on one move, we compared its assigned probability with how often the player chose it. We separated recaptures from other captures.

| Selected group | Positions | Mean favorite probability | Player chose favorite |
|---|---:|---:|---:|
| Tal Rapid checks and captures excluding recaptures | 150 | 92.8% | 82.0% |
| Hikaru Bullet quiet moves | 197 | 86.6% | 80.2% |

The new policy checks up to three recent turns by the same side for threats that are still live. The server can give an alternative extra weight when it continues a threat or offers a concrete idea. Tal favors king pressure, pawn breaks and knight posts. Hikaru favors direct threats and passed pawns. A previously rejected move stays rejected. The adjustment skips check evasions, positions with six or fewer pieces and decisions already changed by tactical focus.

In 1+0 the time adjustment starts below 25 seconds. At 10 seconds or less only the most recent preparation gets the memory bonus. The maximum transfer from the favorite rises from 8 to 12 percentage points by 5 seconds. Missing clock readings use an estimate from the Hikaru 1+0 data for either profile. Stockfish scores are used only for offline review.

## Replay results

We held the position, history, clock inputs and original model probabilities fixed. All 2,389 off-book distributions matched the previous version with the new policy disabled. The table shows the mean probability assigned to the historical move.

| Replay | Changed positions | With a continuation gaining weight | Previous | 6.11.0 |
|---|---:|---:|---:|---:|
| Tal Rapid | 207 of 1,188 | 62 | 57.30% | 57.02% |
| Hikaru Bullet | 203 of 1,201 | 80 | 51.22% | 51.02% |

On the subset with stored engine reviews, the probability of choosing a scored move 50–149 centipawns below the highest recorded score rose from 12.26% to 12.36% for Tal (399 positions) and from 14.90% to 14.95% for Hikaru (401 positions). The 150+ centipawn group rose from 3.93% to 4.06% and 6.93% to 7.03%, respectively. Unscored moves contribute to neither loss group. These small shifts describe this sample only. The replay does not measure game accuracy, win rate or Tal's performance in Bullet.

[Four annotated positions](plan-examples-6.11.0.pgn) include the preceding moves. [Move comparisons](plan-replay-6.11.0.csv) list alternatives gaining more than 0.001 percentage point, with one row per move. Probabilities are fractions. A follow-up value of 1, 0.65 or 0.4 indicates a link to a preparation one, two or three turns ago. Zero indicates a fresh idea. A blank reference loss means no score was available. Replaying a FEN alone omits the history needed for a memory bonus.

## Local checks

Run `python extension/build.py` from the repository root, then `unzip -t downloads/Toby-Alter-Ego-6.11.0-Chrome.zip`. In an environment with the profile dependencies installed, run `python -m unittest profiles.test_extension_play` for move-selection tests.
