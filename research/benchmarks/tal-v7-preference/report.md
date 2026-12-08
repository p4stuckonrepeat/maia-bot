# Tal v7: why targeted learning failed to change decisions, 2026-12-08

**No promotion.** Keep unmodified ChessDS 150M as the reference. The
historical and standalone experiments are exploratory and do not support
replacing the running model. All changes are to the v7 research branch.

## The old fit did learn, but almost never moved a ranking far enough

Recomputed the original objective from the previous 251 fitting rows and
the frozen likelihood/targeted coefficients. The targeted term was not
detached: its scaled gradient had L2 norm 0.00708 at initialization versus
0.10624 for likelihood (6.7%), with cosine −0.248. At the likelihood
solution the targeted norm was still 0.00510, while likelihood and ridge
nearly canceled (combined norm 0.000061). The final targeted joint gradient
was 0.000019. The average cap derivative was about 0.70 at either solution;
roughly 15% of shortlisted scores had derivatives below one half. Neither
a broken gradient nor universal clipping explains the result. The old
fit used ridge and a 0.4 logit cap, not explicit KL.

- Only 156/251 training rows had any searched moves, the historical move
  was in the pool on 123, and extra supervision applied to 46 pairs in 40
  rows. Only 520 of 1,748 historical screen boards had a residual.
- Median per-board largest targeted-versus-likelihood logit change:
  **0.0062**; median incumbent–runner-up margin: **0.840**. On 515 of 520
  active boards, the old margin exceeded the entire observed relative
  shift; the other five also retained the winner.
- An independent-per-move, optimistic cap oracle says 257/520 raw winners
  could move in principle and 88/223 actual misses could become hits.
  That does not respect the shared coefficient vector. It rules out
  "the numerical cap made every change impossible" as the explanation.

## A higher-quality coach exposed a coverage bottleneck

The narrow teacher attempted one prespecified Tal position per sampled
training game, then retained 114 alternatives on 51 boards after
verification. Only **one** choice pair passed, and it fell in a
calibration game, so **zero** affected the optimizer. This narrow
arm is a coverage failure, not a null comparison of trained vetted
and unvetted objectives.

The broadened pre-screen sensitivity verified 218 alternatives on 94
boards and retained five contrasts (two costly exposures, two credible
declined attacks, one preparation/compensation); four entered fitting.
This is not enough to establish a reliable supervision advantage.
Each plausible defense was independently searched at 1,800 and 7,200
nodes after a 6,000-node candidate-defense discovery pass. The entire
bench remained CPU-only. No book annotations entered any fit; the
publisher's attribution corrections and licensing blocker are in
[the method notes](../../V7_PREFERENCE.md).

## Native policy-head adaptation did change decisions, but got worse

Rank-4 adaptation of the 150M policy head's query/key projections,
with the rest frozen. Confidence weighting used KL coefficient
`0.10 + 0.60 × pmax²`, versus a fixed 0.30 control. All five arms below
were scored on exactly 100 positions in 20 game-level held-out windows.
This smaller screen is separate from the full historical table.

| Policy | Exact / 100 | NLL ↓ | Triples / 60 | Fives / 20 |
| --- | ---: | ---: | ---: | ---: |
| 150M | 64 | 0.92545 | 21 | 3 |
| v6 internal | 60 | 0.93087 | 18 | 2 |
| Prior v7 | 63 | 0.93214 | 20 | 3 |
| Native fixed-KL | 61 | 0.93811 | 20 | 2 |
| Native confidence-KL | 61 | 0.93819 | 20 | 2 |

Both head adapters genuinely changed seven top picks. Adaptive KL
improved fit NLL (1.12017→1.07787) but worsened development
(1.25240→1.26106) and screen likelihood. The adaptive arm lost 3 pp
exact versus frozen 150M, with descriptive game-bootstrap 95% CI
−10 to +2 pp. Neither passed development; neither advanced to a
standalone promotion test.

## Independent expert: the calibrated policy abstained

Frozen on a training-only game split. Historical screen: **1,914 Tal
decisions** and **240 matched same-game opponent decisions** in 48 games
after the first 416 deduplicated archive games. This is disjoint from the
named earlier v7 screens, not a certificate of upstream pretraining
non-overlap. Paired 95% historical intervals resample complete games.

| Policy | Exact / 1,914 | NLL ↓ | Novel late triples | Novel late fives / 1,004 |
| --- | ---: | ---: | ---: | ---: |
| ChessDS 150M | 1,266 (66.14%) | 0.99471 | 289/1098 | 96 |
| V6 internal | 1,256 (65.62%) | 0.99193 | 279/1098 | 80 |
| Prior v7 pairs | 1,264 (66.04%) | 0.99620 | 285/1098 | 88 |
| Calibrated preference expert (α=0) | 1,266 (66.14%) | 0.99471 | 289/1098 | 96 |
| Fixed 0.10 blend (diagnostic) | 1,267 (66.20%) | 1.01576 | 287/1098 | 95 |
| Unblended expert (diagnostic) | 373 (19.49%) | 2.92998 | 22/1098 | 1 |

- Every calibrated expert arm selected zero. This includes Tal-only,
  contrastive, shuffled, and both coach variants. More than 1,300 Tal
  rows were eligible for contrastive support, so this is not failure
  to implement the gate. Even on the train-only calibration games, the
  contrastive NLL was 1.02623 at zero vs 1.03724 at 0.05 and 1.04888
  at 0.10. Preserve the prior rather than forcing stylistic changes.
- On 240 paired trials the head identities were correct 51.25% of the
  time (95% CI 45.42–57.92%). Against within-pair shuffled labels the
  paired gain was +9.58 pp (95% CI +0.83 to +18.75), but the shuffled
  head was below chance and the intended head was not reliably above
  chance. This is evidence against claiming validated Tal identity.
  With four active coached comparisons it was 51.67% (45.83–58.33%).
- The fixed blend changed nine top moves and gained **one** exact hit;
  its exact-rate change is +0.05 pp (95% CI −0.17 to +0.28).
  NLL **worsened by 0.02105** (95% CI +0.01688 to +0.02452). The
  broader coached blend did not rescue this (NLL 1.01617 vs 0.99471
  frozen). On identical late pressure opportunities, the fixed
  blend added two false positives (29→31) without raising true
  positives (55). The unblended expert selected 142 false pressure
  positives and only 48 true positives. A learned pressure preference
  is not automatically authentic.
- V6 had slightly lower NLL than 150M on this screen (−0.00278; CI
  −0.00883 to +0.00319), but fewer exact moves and fewer novel late
  fives (80 vs 96). It is not the selected reference.

## Opening-diverse standalone play

Twelve opening families with both colors, Stockfish 17.1 at 600 nodes
and a 240-ply cap. Reused the 48 exact earlier control games, added 24
control games in four new openings and ran both new Expert conditions
over all 24 starts: 72 newly played games, 120 verified arm-game
records in all. All ended under the rules and none was capped.
The zero-gated expert reproduced all 24 full 150M game trajectories.
The diagnostic blend changed four full trajectories; two results
improved and two worsened, leaving **9 wins, 13 draws, two losses**,
the same as 150M. W/D/L is not a strength or selection claim.

Opportunity-matched late-play rates in the fixed-blend matrix:

| Policy | Pressure growth | Quiet pressure | Moved-piece exposure |
| --- | ---: | ---: | ---: |
| Historical Tal | 12.07% | 6.52% | 1.95% |
| ChessDS 150M | 11.98% | 6.89% | 1.26% |
| V6 internal | 11.25% | 6.47% | 1.79% |
| Prior v7 pairs | 11.62% | 6.26% | 1.15% |
| Fixed diagnostic | 12.00% | 6.38% | 1.08% |

The diagnostic pressure gap did not materially improve. The paired
opening-cluster 95% interval for its change in absolute pressure gap
versus 150M was −1.08 to +1.29 pp. Exposure was *further* from Tal
than the v6 point estimate; a lower exposure rate is not inherently
better imitation. Twelve clusters and shallow referee play cannot
establish stronger authenticity.

- [Machine-readable measurements and settings](measurements.json)
- [Complete verified standalone game scores](standalone-games.pgn)
- [Reproduction and methodology](../../V7_PREFERENCE.md)
- [Automated tests](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48111934152)
