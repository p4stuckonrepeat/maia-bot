# Human-play measurements and assumptions

## What the sources support

**Thinking time.** [Sigman et al. (2010), figures 1–2 and 5](https://doi.org/10.3389/fnins.2010.00060)
analyzed three-minute games without increment. Opening and late moves had
power-law-like tails, and middle-game decisions had especially long tails.
Players above 1900 played openings faster and middlegames slower than players
below 1400. By move 40 the groups had used 77.9% and 74.7% of the clock,
respectively. [Zhou et al., preprint, table S1](https://doi.org/10.31234/w7z5w)
report 6,752,392 decisions, 74.9% in blitz. The pooled median was 4 s,
mean 6.74 s, SD 9.80 s and 95th percentile 22 s. Exclusions, increment
and time control matter. A single log-normal is a convenient working
distribution for ordinary decisions. Forced moves and pressure form a mixture.

**Complexity.** Sigman et al. found that mean time and entropy of observed
move types by move number rose together early and diverged late. This differs
from entropy of a model's legal policy in one position. [Complexity and
Satisficing](https://doi.org/10.3386/w30002) links complexity to choice and
shows that skill and time moderate its effect. Zhou et al. use deep-search
gain as a complexity-related measure. Their reported Pearson correlation of
about 0.32 measures split-half reliability. It cannot serve as the correlation
between policy entropy and seconds. No directly comparable published Pearson
coefficient was identified. Use r > 0.25 as a design check and investigate
0.25–0.50 in a held-out sample stratified by clock and phase.

**Errors and recovery.** [McIlroy-Young et al., section 5](https://arxiv.org/abs/2006.01855)
define a blunder by losing at least ten percentage points of win probability.
[Anderson et al.](https://arxiv.org/abs/1606.04956) study tablebase outcome
changes in endgames. Neither definition is equivalent to losing 150 cp.
There is no verified basis here for assigning 10–12% at 100 cp to a 1500.
The existing [Lichess sample](../calibration/human-stats.json) gives
these descriptive anchors. The 1600 row is only a neighboring reference for
1500. Its players are outside the 1500 ±50 band except at the boundary.

| Lichess | ≥150 cp per game, both colors | Per ply | Mean game ACPL | Sample variance of game ACPL |
|---|---:|---:|---:|---:|
| 1600 | 6.98 | 9.81% | 61.47 | 815.16 |
| 2000 | 5.65 | 7.85% | 50.66 | 343.99 |
| 2200 | 5.22 | 7.29% | 46.73 | 422.17 |

Use 7–13%, 5–11% and 4–10% for exploratory sensitivity at 1500, 2000
and 2200, respectively. These round outward around a neighboring or observed
rate and allow several points for speed mix. They are not confidence intervals.
For recovery, preregister regaining half the lost evaluation within the next
five own moves and stratify by whether the opponent returned the advantage.
No comparable recovery percentages were located. Explore the full 0–100%
range until measured, and distinguish censored games from failures.

**Conversion.** The [Lichess evaluation transform](https://lichess.org/page/accuracy)
maps +300 and +600 cp to approximately 75.1% and 90.1% Win%. This is a
model-based sensitivity range. It does not measure the fraction of games won
after first reaching that band. Sigman et al. found +3 and about 17 s against
25 s could correspond to equal winning chances. Report actual wins, draws,
and losses on first entry, with clock strata. Avoid counting every move from
the same winning game as a separate success.

**Sessions.** [Liu et al.](https://doi.org/10.1109/TG.2026.3754938) study
5.7 million blitz games from 400 players. Losing streaks accompany higher
blunder rates, but history provided little additional prediction given the
position. The result does not identify a causal fatigue curve. No matching
session-length, pause or Elo-drift quantiles were verified. The requested
5–15 games, 5–40 s pause, 80/15/5% weights and 10–15 point total drift are
simulation assumptions. Test a zero-drift control and vary the inactivity
cutoff before estimating session length. Ten to fifteen Elo corresponds
to about 1.4–2.2 expected-score percentage points at even strength under
the standard logistic Elo model. Maia conditioning need not realize that shift.

**Smoothness.** Zhou et al. report pooled per-move CPL median 12, mean
84.40 and SD 187.80 cp. Their measurement differs from variance across game
means and variance of signed evaluation changes. No matched distribution
for the latter was located. Use the cached game-level variance range of
roughly 340–820 cp² only for comparable game-level calculations. Do not
compare those numbers with the per-ply variance below.

## Implementation and scope

The Lichess BOT uses config.yml, config-tal.yml or config-hikaru.yml.
The separate ChessDS HTTP service is outside this experiment. No human games
are downloaded or rescored. The older weighted timing buckets and assist
and guard settings remain for baseline comparisons. The original Hikaru
assist thresholds were 100/150 cp, default 200/300 cp, and Tal disabled that
assist. All three profiles also had a separate veto.

The original shared quality_filter replaced both vetoes. Before the [band update](band-style.md), an ordinary move survived unless
a candidate with at least 15% policy mass beats it by more than 250 cp,
the mover is at least −300 cp and the last five own turns had no intervention.
The separate sacrifice preference stays enabled where configured. The
quality thresholds and cooldown are experimental. A large cp gap cannot
identify a hallucination with certainty.

Timing uses normalized Shannon entropy over all legal root logits as captured
from the existing Maia forward pass. Ordinary medians at entropy 0.48 use
the requested 4.5/6.5/8.5 s anchors with linear interpolation and flat
endpoints. Treat 4–5, 6–7 and 8–9 s as exploratory ranges, especially for
longer controls. They do not specify unconditional medians. A 3+0 player
has only 4.5 s per move over 40 moves. The default log SD of 0.65, exponential
entropy slope of 2, Gaussian noise clipped to ±0.8 s, 20% trouble threshold
and 35 Elo pressure penalty are model settings. Under pressure both location
and log spread contract. Computation counts toward the wait. Zero remaining
safe time disables waiting. Network jitter and server clock quantization
can still produce identical observed timestamps.

Obvious or potential recapture positions bound the Maia child-value batch
to four moves while retaining full root entropy. Forced replies skip optional
MCTS. Tal reuses available scored candidates. These compute limits can
affect the shortlist. The audit compares the combined change including this
effect. These statements describe the historical run. The current band configuration
adds a scheduled error check before style selection.

A sitting draws an Elo/time pair from (0, 1), (−40, 0.95), (−100, 0.85).
The session profile is fixed at startup. The final game reaches the sampled
fatigue offset. Scheduling pauses are earliest admission times. Opponent
availability can lengthen them and the workflow deadline can shorten a
sitting. Resignation is opt-in via resign_threshold_cp and disabled by
default so losing positions remain observable.

## Reproduction

Use the repository dependencies, the Maia3 revision pinned in the BOT
workflow and the Tal and Hikaru 79M checkpoints from the repository releases.
Run from the repository root. No BOT token is needed.

```sh
python -m unittest tests.test_human_play tests.test_book_reentry
python -m tools.verify_distribution --models /path/to/checkpoints --stockfish /usr/games/stockfish --elo 2000 --moves 120 --seed 714 --log moves.jsonl
python -m tools.verify_distribution --replay --log docs/paired-2000.jsonl
```

The example pairs both selectors at each FEN on the new self-play trajectory
with the same random state. Tal and Hikaru alternate colors across games.
Both players use 2000 as the self-rating input. Opponent conditioning retains
the configured 2600. Opening books are disabled and the sitting is held
at normal strength, with no clock pressure. There is no live server or sleep.
Each decision logs its sampled target and observed compute duration. Estimated
elapsed time is their maximum. Network transit and scheduling are excluded.

The archived paired-2000 log uses the previous timing buckets and both
original vetoes as its baseline. Its replay now flags missing memory traces.
The [memory audit](memory-audit.md) held timing and guard fixed. The
[current harness](band-style.md) keeps memory on and compares the new
schedule, timing, memory weights and guard to commit 06e0820.
The changed path includes the time-saving candidate cap, so differences
cannot be attributed solely to the filter. Stockfish 15.1 scores both
choices independently at 5,000 nodes with a cleared hash and ±1,000 cp
clipping. Accuracy counts losses ≤30 cp. Blunders count losses ≥150 cp.
Curve variance is the sample variance of White-perspective changes in cp².
The last game can be partial. A small number of games cannot establish
a population distribution or a causal treatment effect.

The gate requires the sampled 95th percentile to be at least twice the
median, log-duration normal Q-Q correlation ≥0.95 on non-forced moves,
Pearson r >0.25 for both sampled and elapsed times, and mean forced time
under 1 s on both measures. The Q-Q statistic is a diagnostic rather than
a goodness-of-fit test. The current blunder gate uses the formula in bot/blunder.py with an
absolute tolerance of 1.5 percentage points. A custom --blunder-range
adds an extra check. See the [band study](band-style.md) for the updated
timing and style gates. A failed gate returns exit code 1.
The histogram has upper-exclusive bins split at 1, 2, 4, 8, 16 and 32 s.

## Example result at 2000

The [120-ply paired log](paired-2000.jsonl) and [machine-readable
report](verification-2000.json) use seed 714. The first implementation
used a generic 1–15% sanity check for blunders. That check passed. The
final replay uses the rating-specific exploratory range and **fails**
at 2.50%. The signed changes were rescored from the saved game sequence
and all 240 loss values agreed with the original pass.

| Measure | Previous | Updated |
|---|---:|---:|
| Sampled median, s | 1.49 | 5.25 |
| Non-forced median, s | 2.10 | 6.51 |
| Estimated elapsed median, s | 2.71 | 5.25 |
| Sampled p95, s | 10.72 | 14.50 |
| Log Q-Q correlation | 0.992 | 0.984 |
| Entropy vs sampled time | 0.419 | 0.474 |
| Entropy vs elapsed time | 0.349 | 0.467 |
| Forced mean including compute, s | 1.945 | 0.646 |
| Forced moves at least 1 s | 24/25 | 0/26 |
| ≥150 cp | 1/120 | 3/120 |
| ≤30 cp | 78.33% | 77.50% |
| ACPL | 19.43 | 22.94 |
| Signed change variance, cp² | 1952.67 | 3677.99 |

The old timing distribution was already long-tailed. The combined changes
altered 16 decisions. The new filter intervened zero times. Loosening that
filter further cannot change these observed decisions. The cached 2000
reference has 7.85% blunders and 64.64% accuracy with a different speed mix.
This comparison does not certify human equivalence. Session and time-pressure
effects have unit coverage only. Separate cohorts would be needed to estimate
recovery, conversion and fatigue by rating and speed.
