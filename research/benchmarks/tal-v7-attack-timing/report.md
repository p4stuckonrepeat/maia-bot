# Tal v7: attack timing, structure, and persistence

**Keep frozen ChessDS 150M and its default decoding as the reference.**
The strongest result is a broader, cleaner score corpus and a small
forecasting signal, not a better opponent. Neither a new model nor a
temperature setting qualified for promotion. Existing v6 is unchanged.

## Data: more games, still few sustained quiet attacks

The provenance audit verified 2,399 distinct completed PGN Mentor scores.
After the 464 earlier benchmark games and matched showcase scores were
quarantined, the normalized event/site/year split contains **1,391 fit**,
**180 development**, **126 screen**, and a **230-game locked reserve**.
The reserve was written and fingerprinted but not read by filters,
feature extraction, fitting or benchmarks. A separate 300-game source
overlapped exactly on 193 scores; 107 nonexact records were not deemed
verified new games or merged. No published commentary was used.

The larger fit pool supplies **13,914 eligible non-forced middlegame
decisions**, with 488 pressure onsets, 92 that survived three actual
opposing replies, 90 that also retained a physical attacking piece
across those replies, and **only 13** of those with the specified quiet
lead-in. There are also 100 onsets with insufficient continuation for the
three-reply label; early finishes aren't proof an attack failed. A large
score set gives dense intermediate supervision, but the strict composite
label remains sparse. Piece lineage tracks moves, promotions, castles and
captures; these are observed geometric transitions, not tactical soundness.

### The showcase is not a representative sample

All nine unambiguous games from the public showcase selected before scoring are Tal
wins, versus 670/1,697 (39.5%) in the ordinary isolated pool. Attack
onset: **8.82%** in the nine vs **3.46%** across ordinary games. Against
45 fixed same-color, same-result, similar-year and similar-length
controls the rates are 8.82% vs 3.76% (difference +5.06 pp;
matched-game-set 95% CI −0.16 to +10.63 pp).
Conditional three-reply persistence was 25.0% vs 13.6% in the matched
sample; 95% CI for the difference −9.62 to +35.72 pp. Those examples
can skew a model toward attack opportunities, but this sample cannot
establish a population effect for persistence. The ambiguous tenth match
was not guessed.

### Tal vs comparable players

Score-only 1961–81 audit, excluding focal-player head-to-head games,
with 703 Tal, 655 Bronstein, 811 Petrosian and 543 Karpov games.
Match era, color, phase, material, pressure and check status; reweight
90 common strata to Tal. Distinct proxy from the piece-lineage test:

| Player | Quiet preparation | Sustained pressure | Sustained material deficit |
| --- | ---: | ---: | ---: |
| Tal | 7.14% | 4.00% | 1.12% |
| Bronstein | 7.05% | 3.75% | 0.72% |
| Petrosian | 5.97% | 3.02% | 0.54% |
| Karpov | 6.30% | 3.05% | 0.33% |

Tal's quiet-preparation lead over Petrosian was +1.17 pp (game-bootstrap
95% +0.34 to +2.06) and persisted in common-opponent and recorded-rating
checks, but not after additionally matching mobility/opening bins
(+1.49 pp, −0.14 to +2.97). The sustained-pressure difference vs
Petrosian was +0.98 pp (+0.43 to +1.59) in the main comparison.
Differences in quiet preparation vs Bronstein and Karpov were unresolved.
The apparent material-deficit differences did not survive the stricter
rating/opponent checks. Do not equate holding a material deficit with a
deliberate or sound sacrifice.

## A dense temporal model, tested as a forecast, not an opponent

CPU pilot: 320 fit games and 16,686 actor decisions including 8,350 Tal
decisions, using completed scores and both players' actual trajectories.
After stricter 12-ply/exact-position filtering, development had 77 games
and the screen 44 games (2,237 decisions, 1,121 Tal).
A causal ordered GRU predicted the next three decision-turn labels.
Prefix-truncation checks passed on 32 records.

On the screened games, aggregate binary cross-entropy was **0.37594**
ordered vs **0.37818** snapshot and **0.37712** shuffled. Paired
whole-game deltas were −0.00224 (95% −0.00416 to −0.00034) and
−0.00118 (−0.00207 to −0.00036). The Tal-only ordered improvement over
snapshot was unresolved (−0.00193, −0.00445 to +0.00056).
Development was also inconclusive (ordered 0.34522 vs snapshot 0.34504).
Direct pressure improved more consistently than quiet or durable
pressure. Quiet forecasts worsened at horizons one and two, and durable
ring gain did not consistently improve. This is a different dense target,
but **not** evidence of improved attack planning or move choice.
No forecast was fed into the service or used to select moves.

## Frozen 150M: calibration versus actual play

Same 2,404 Tal turns in the first 64 verified screen games, same legal
moves, same move-stack history. Temperatures change probabilities but not
rank ordering. The original temperature is the probability reference;
the standalone reference below is native greedy play.

| Temperature | Top-1 exact | Expected exact if sampling | NLL ↓ | Multiclass Brier ↓ |
| --- | ---: | ---: | ---: | ---: |
| 1.00 | 63.77% | 53.14% | 1.00630 | 0.47412 |
| 0.70 | 63.77% | 57.54% | 1.07570 | 0.48875 |
| 0.45 | 63.77% | 60.78% | 1.34380 | 0.53008 |

NLL changes were +0.06940 (paired 95% +0.05466 to +0.08448)
and +0.33749 (+0.29600 to +0.37986). The probability put on
a typical actual move rose while rare historical alternatives were
over-penalized. Expected quiet pressure declined (6.88→6.64→6.39%;
Tal 7.40% on these same boards), not evidence of more accurate quiet
preparation. Event/site/year cluster sensitivity agreed overall.

### Standalone: 72 verified games, one uniform stream

Twenty-four fixtures per policy, 12 openings with both colors,
identical 600-node Stockfish 17.1 and 240-ply cap; 24 exact prior
control rollout games were reused, 48 temperature games newly played.
The two temperature runs shared deterministic opening/color/turn keyed
uniform variates. T=.45 chose non-greedy 249/1,240 times and T=.70
498/1,588. Greedy went 9W–13D–2L, .45 8W–9D–7L, .70 6W–11D–6L plus
one capped unfinished game. These W/D/L records are descriptive,
not a strength rating.

| Actual-path proxy | Tal screen | Greedy | T=.45 | T=.70 |
| --- | ---: | ---: | ---: | ---: |
| Pressure launch (broad geometry) | 7.68% | 8.28% | 5.77% | 5.73% |
| Two-reply persistence conditional on launch | 28.42% | 29.63% | 33.33% | 42.86% |
| Delayed quiet preparation (one-response proxy) | 2.86% | 7.73% | 2.92% | 3.99% |

Both temperatures narrowed this **one** delayed-quiet-prep gap
(.45 absolute-gap change −4.76 pp, paired 95% −7.07 to −1.37;
.70 −3.61 pp, −6.87 to −0.48). There was no reliable gain in
conditional persistence or sustained coordination. The independent
stricter piece-lineage check found **one** coherent three-reply attack
under each decoder and **zero** with its quiet lead-in. On positionally
matched support, the stricter launch rates were 3.62% greedy, 2.53%
at .45, 1.58% at .70, and 3.53% historical; .70−greedy was −2.04 pp
(−3.52 to −0.30) but the change in historical distance was uncertain.
The historical comparators faced different opponents. Only 12 opening
clusters, one common random stream and a few sustained attacks limit
generalization. All intervals are exploratory; no criterion was tuned
on the locked reserve.

- [Method, provenance and citations](../../V7_ATTACK_TIMING.md)
- [Machine-readable measurements and settings](measurements.json)
- [Matched standalone game scores, including the labeled cap](standalone-games.pgn)
- [Automated tests](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48114860766)
