# Tal v7: pressure versus exposure, 2026-12-08

**No promotion.** The 64-game primary rollout did not reproduce v6's
initial pressure advantage. The targeted reranker preserved v6-like
closed-loop pressure and gave a lower *piece-exposure proxy*, but the
uncertainty includes no effect. It selected more, not fewer, costly
exposures on the matched historical positions and did not improve exact
predictions. Keep the existing deployment unchanged.

## Fresh historical comparison

All policies received the same 1,748 legal positions from 48 completed
Tal game scores and the same historical prefixes. The deterministic
PGN Mentor screen begins after the first 368 archive games, excludes
exact and truncated duplicates, and is separate from the named prior v7
screens. Unknown upstream training overlap is not ruled out.
The fit used 251 moves in 64 sampled games (156 eligible searched
positions, 46 weighted contrasts across 40 moves); the next 32 supplied
1,063 development decisions. Neither model used annotations or saw the
screen before freezing. 3,000 paired whole-game bootstrap resamples are
descriptive; there is no multiple-comparison adjustment.

| Policy | Exact / 1,748 | NLL ↓ | Novel late triples / 943 | Novel late fives / 858 | Quiet preparation / 50 | Sustained deficit / 12 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| ChessDS 150M | 1,096 (62.70%) | 1.05280 | 179 | 49 | 20 | 8 |
| v6 internal depth 8/rank 8 | 1,091 (62.41%) | 1.04279 | 183 | 50 | 21 | 6 |
| Prior v7 targeted pairs | 1,095 (62.64%) | 1.05479 | 181 | 50 | 20 | 8 |
| Likelihood-only reranker | 1,089 (62.30%) | 1.04317 | 176 | 46 | 20 | 8 |
| Targeted counterfactual reranker | 1,089 (62.30%) | 1.04293 | 176 | 46 | 20 | 8 |

- V6 improved NLL by 0.01001 relative to 150M (95% interval for Δ:
  −0.01582 to −0.00416), but its exact rate was 0.29 percentage points
  lower (−0.95 to +0.42 pp).
- The targeted arm fell 0.11 pp below v6 exact (−0.57 to +0.34 pp).
  Its NLL difference of +0.00014 (worse; CI −0.00209 to +0.00228)
  is effectively unresolved. Late 3- and 5-move exact streaks fell by
  seven and four respectively; intervals include zero. Quiet
  preparation fell from 21 to 20 exact picks. The deficit slice went
  from six to eight exact picks but contains only 12 decisions.
- The targeted objective and plain likelihood chose **identical**
  top moves on all 1,748 decisions. Their NLLs differed by −0.00023
  (targeted minus likelihood); mean total variation was 0.00033.
  Their stronger-looking pressure proxy did not come from the targeted
  supervision, and is not proof of better imitation.

## Counterfactual checks

- The shortlist audit covered 520 eligible non-check middlegame boards
  and 1,886 searched alternatives. There were 132 boards with distinct
  quiet and initiative options, but only 23 where at least one such pair
  was within 35 cp at both budgets. The best searched response is not a
  claim about every legal defense.
- Against v6, the new targeted arm chose 44 vs 35 initiative proxies
  (+1.73 pp, paired CI +0.57 to +3.08) but also 20 vs 16 exposure
  proxies. Costly exposure **rose from one to two**; feasible exposure
  rose from 10 to 12. The likelihood-only arm returned the same choices.
  This is evidence against the intended selective-risk improvement.
- In the 81 examined historical choices where the strongest defensive
  move agreed across budgets with a gap of at least 50 cp, the actual
  opponent played that move 67 times. The condition is selection-biased
  and based on partially searched replies, not a calibrated model of
  human defensive difficulty.
- A 32-position fit-pool depth check re-evaluated 116 moves at
  1,000/4,000 vs 250/1,000 nodes. The costly-exposure flag flipped for
  six of the 17 moves flagged by either budget pair, and the hard-defense
  flag flipped for 18 of 44. There were no robust quiet-preparation flags
  at either depth in that sample.
- A separate explicit-continuation probe found just seven eligible
  near-quality quiet/direct attacking pairs in the fit subset. Three
  pairs had two complete four-ply defense lines for both alternatives.
  Neither move showed sustained extra pressure in those three pairs.
  That is sparse coverage, not evidence that Tal did not plan ahead.

## 64 completed standalone games: the early v6 pressure signal did not repeat

Primary matrix: eight fixed 10-ply opening families, each color, each of
four policies, against Stockfish 17.1 at exactly 600 nodes per response.
All 64 completed and replayed legally; none hit the 240-ply cap. Identical
fixture criteria and a fresh referee hash per reply. The earlier study used
four starts per policy and a different referee protocol, so this is a
robustness check, not an exact replication. W/D/L is descriptive, not a
model-selection or Elo metric.

Percentages below are opportunity-matched late-play rates standardized to
Tal's phase/check/material strata. Parentheses are matched opportunities,
not games. Intervals pair both colors in each opening cluster and hold the
historical reference distribution fixed. These outcomes can be sensitive
to divergent opponent lines and are not direct estimates of attacking intent.

| Policy | Pressure growth | Quiet pressure | Moved-piece exposure | W/D/L |
| --- | ---: | ---: | ---: | ---: |
| Historical reference | 14.83% (472) | 11.11% (297) | 1.05% (949) | n/a |
| ChessDS 150M | 13.26% (261) | 9.90% (180) | 1.20% (453) | 6/8/2 |
| v6 internal | 9.85% (258) | 6.55% (182) | 1.73% (467) | 7/4/5 |
| Prior v7 targeted pairs | 12.18% (252) | 9.52% (175) | 1.22% (445) | 7/7/2 |
| New targeted counterfactual | 9.89% (257) | 6.61% (172) | 1.27% (479) | 7/5/4 |

The targeted candidate matched the v6 trajectory exactly in 13 of 16
games and ran the coach on 332 of 754 policy turns. Moved-piece exposure
fell 0.46 percentage points against v6 (paired 95% CI −1.80 to +0.06 pp),
but this is not an established reduction in *unjustified* exposure.
Pressure growth changed +0.04 pp (−2.96 to +1.21) and quiet pressure
+0.06 pp (−2.53 to +1.18). First-25-turn sensitivity also remained
inconclusive. On this expanded schedule 150M was closer than v6 and the
new candidate on all three shown motifs.

The separate likelihood-only ablation finished another 16 games and
produced **the same 16 complete move sequences** as targeted reranking,
not additional independent evidence. The objectives had the same greedy
behavior both in replay and in this closed-loop sample.

CPU-only: Stockfish coverage is deliberately limited and reply labels
changed with depth. Eight opening clusters and 46 weighted training
contrasts do not support a release claim. The next meaningful test is
better-labeled same-position choice sets with more complete defensive
coverage, not a larger generic history window.

- [Machine-readable measurements, fingerprints and intervals](measurements.json)
- [80 legal game scores, including the 16 matched objective-ablation replays](rollouts.pgn)
- [Reproduction and method](../../V7_COUNTERFACTUAL.md)
- [Automated tests](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48109186974)
