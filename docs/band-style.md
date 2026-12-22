# Band errors and player-style diagnostics

## Findings and scope

[McIlroy-Young et al., Behavioral Stylometry, section 5](https://arxiv.org/abs/2208.01366)
report 92.6% top-one identification within a narrow rating range around 1900.
That establishes measurable individual variation. It does not label players
as Tal or Nakamura imitators. [Maia, section 5](https://arxiv.org/abs/2006.01855)
uses a ten-percentage-point win-probability drop to define a blunder.
[Anderson et al.](https://arxiv.org/abs/1606.04956) use tablebase outcome
changes. Neither establishes a 250 or 500 cp cutoff. [Sigman et al., figures
1–2 and 5](https://doi.org/10.3389/fnins.2010.00060) document long-tailed,
phase-dependent response times in three-minute games. Their entropy measure
differs from per-position Maia policy entropy. The requested 0.40–0.50
correlation is an engineering target. I found no comparable published coefficient.

No study located supplies jointly rated, clock-matched, named-style cohorts.
I measured the following from the published game records. The elite archives
describe those players across their careers. They cannot establish how often
a 2000-rated imitator would try or succeed at a particular idea.

## Descriptive fingerprints

[PGN Mentor Tal](https://www.pgnmentor.com/players/Tal.zip) and
[Nakamura](https://www.pgnmentor.com/players/Nakamura.zip) contribute 400
games each, sampled without replacement with seed 714. The script pins both
ZIP hashes. The 2000 column uses all 100 already cached
[Lichess open database](https://database.lichess.org/) games with both
players within 50 points. These are Lichess ratings, without a FIDE mapping.
No new games were pulled from Lichess. See [counts](style-reference.json).
All rates below use decisions from move 9 onward unless a subset is specified.

| Measure | Lichess 2000 | Tal | Nakamura |
|---|---:|---:|---:|
| Decisions | 5,600 | 11,046 | 16,074 |
| Material offers | 1.14% | 0.98% | 0.61% |
| Offers within 30 cp | 27/64 | 62/108 | 64/98 |
| Offers losing ≥150 cp | 21/64 | 3/108 | 7/98 |
| Checks | 8.70% | 6.04% | 6.92% |
| Captures | 25.61% | 24.19% | 21.10% |
| Check count / capture count | 0.34 | 0.25 | 0.33 |
| Piece into enemy half | 23.43% | 24.52% | 22.86% |
| Kingside pawn advance | 5.34% | 5.09% | 5.46% |
| Median such move | 29 | 28 | 31 |
| Pawn move to pawn-defended square | 8.30% | 7.31% | 7.38% |
| Quiet additional coverage | 53.91% | 57.83% | 59.65% |
| Equal-value non-pawn capture | 7.05% | 7.23% | 5.79% |
| Rook lift | 1.23% | 1.48% | 1.23% |
| Median rook lift move | 24 | 25 | 27 |
| Median first observation with ≤12 pieces | 40 | 42 | 44 |
| White 1.e4 / 1.d4 / 1.Nf3 / 1.c4 | 58/23/5/4 of 100 | 115/29/30/23 of 199 | 69/38/64/10 of 213 |

The master ECO A/B/C/D/E counts including both colors were 92/111/76/64/57
and 149/88/88/49/26 respectively. First moves are a coarser choice than
opening families. The cached 2000 games have no ECO field. Compare these
with play from randomized starts only after controlling the opponent's reply.
The harness disables books and the old log covers a single game, so it
cannot estimate either bot's opening distribution.

An offer exposes the moved non-king piece to a cheaper attacker even after
crediting the captured piece, using pawn/minor/rook/queen values 1/3/5/9.
This is geometric and includes pinned attackers. It cannot establish intent,
exchange sequences or game-winning success. The separate [Tal study](../tal/study-report.md)
found 230 piece sacrifices in 46,000 decisions, 177 within 30 cp under its
own PV definition. Its 3.8% feature is a different measure. A piece entering
the opponent's half proxies activity, with no established material threshold.
Kingside advances end on f–h at relative rank four or beyond. A rook lift goes
from the home rank to relative rank three or four. Quiet coverage adds a
defended friendly non-pawn square without check or capture. This includes
incidental defense and cannot identify prophylactic intent. Equal-value
captures approximate simplification. Entry medians exclude games never
observed with 12 or fewer pieces.

Neither sampled archive includes clock comments. Cached human medians were
2 seconds at moves 10–15 and 2 seconds at 30–40. Of 5,400 reconstructible
times, 489 were below a second. 34 games used 60+0 and 21 used 180+0.
The clock precision, increments and speed mix make this an unsuitable target
for unclocked self-play. Fast moves cannot be identified as premoves.
No defensible player-specific premove percentage was found.

## Baseline diagnosis

From [the original memory log](memory-2000.jsonl), each side had 52
decisions from move 9 onward. Tal gave check 9.62% of the time vs 6.04%
in his archive, captured 25.00% vs 24.19%, and entered the enemy half
30.77% vs 24.52%. Kingside advances were 3.85% with median move 58.5
(two events), versus 5.09% at move 28. Zero geometric offers are unsurprising
with only about half an offer expected. Early/late median targets were
8.57/3.37 seconds. A blanket increase to all attacking moves lacks support.

Hikaru captured 15.38% vs 21.10% in the archive and added quiet coverage
71.15% vs 59.65%. Linked pawn moves were 7.69% vs 7.38%, equal-value
captures 5.77% vs 5.79%, and the one rook lift came at move 19 vs median
27. Endgame entry was move 42 vs 44. Early/late medians were 5.46/3.04
seconds and 17.31% of sampled times were below one second. There was no
clock-matched human comparison. One game cannot distinguish position effects
from persistent differences in style.

## Proxy gate

The geometric features differentiate the two elite archives directionally.
Tal has more offers and captures than Nakamura, though neither exceeds
the mixed human offer rate. Nakamura adds quiet coverage more often.
In each human game, classify each mover using only moves 9–16. If checks or
captures (count each move once) equal or exceed quiet coverage, use the
forcing proxy. Otherwise use the quiet proxy. This eight-decision split is a
design choice to reserve later decisions. Score from move 17 onward.
These groups are defined by behavior in a game, without self-reported style.

| 2000 proxy | Attempts / decisions | Within 30 cp / attempts | ≥150 cp / attempts |
|---|---:|---:|---:|
| Forcing, material offer | 10/983 | 4/10 | 5/10 |
| Quiet, added coverage | 1,645/3,017 | 944/1,645 | 202/1,645 |

Scoring uses Stockfish 15.1 at 5,000 nodes with cleared hash, successive
mover evaluations clipped at ±1,000 cp. A move losing 31 cp need not be a
failed sacrifice. The evidence does not establish that most 2000-rated
Tal imitators fail. In particular, five of ten is too sparse.

The harness requires overlapping [95% Wilson intervals](https://doi.org/10.1080/01621459.1927.10502953)
for both attempt frequency and conditional soundness. A half-width above
20 percentage points on either side returns insufficient evidence. This
exploratory precision rule rejects estimates unable to separate 40% from
80% even approximately. The forcing reference itself fails this rule.
Reference gaps fail closed. Overlap is a compatibility check, not an
equivalence test. Within-game dependence can narrow these intervals
artificially. A validation study needs independent player labels, multiple
games per player, player-clustered uncertainty and matched time controls.

## Proposed profile experiments

Keep the rating schedule, clock model and post-selection error evaluation
shared across profiles. Estimate success within each attempt class. Style
should change the chance of attempting an idea among ordinary eligible
moves. It should never veto a scheduled error. The current schedule alone
cannot guarantee conditional success. A later study should estimate loss
distributions by rating, motif and opportunity before fitting that interaction.

The following YAML diffs are proposals only. The existing weights are from
the two shipped profiles. A 0.05 log-weight step is one existing plan bonus
at the 1500 anchor, about a 5% odds change before temperature. Test zero,
one and two steps on held-out games. These are sensitivity ranges, without
a claimed population fit. The Tal profile overproduced checks and forward
moves, and Hikaru underproduced captures while trade frequency was close.

```diff
# config-tal.yml
-  weights: {aggression: 0.85, structure: 0.4, technique: 0.45}
+  weights: {aggression: 0.80, structure: 0.4, technique: 0.45}
# config-hikaru.yml
-  weights: {aggression: 0.55, structure: 0.65, technique: 0.8}
+  weights: {aggression: 0.60, structure: 0.65, technique: 0.8}
```

For Tal, separately test a 0–0.10 bonus restricted to eligible kingside
advances before move 29 (the pooled median). For Hikaru, monitor capture
rate alongside quiet coverage and reject increases in checks if the archive
gap widens. Track open-book first moves by color and the full distribution
of lift and endgame entry times. Hold timing fixed until clock-matched
references exist. The phase medians, quick-move share, and entry timings
above are descriptive diagnostics only.

## Implemented band changes

All three Maia YAML files carry the schedule. The rating inputs in the
profile files are unchanged. The offline harness overrides self Elo to
2000, with configured opponent conditioning at 2600. Sessions use the
effective Maia input including fatigue and pressure. The existing ChessDS
HTTP budget remains separate. These results do not validate ChessDS.

| Nearest effective Elo anchor | Plan bonus or contradiction cost | Threefold cost when above −200 cp |
|---|---:|---:|
| 1500 | 0.050 | 0.30 |
| 2000 | 0.020 | 0.15 |
| 2200 | 0.015 | 0.10 |

The first two anchors follow the requested design. The 2200 row is a
smaller exploratory correction. A losing mover pays no repetition cost.
Book choices bypass the policy path. On a policy decision, the Maia root
hook retains all positive legal priors before the fast child-value cap.
With the Stockfish evaluator present, one independent roll uses
`max(0.03, 0.10 - (elo - 1500) * 0.00006)`. At 1500, 2000 and 2200 this
is 10.0%, 7.0% and 5.8%. The explicit formula takes precedence over the
different illustrative percentages. No evaluator means no synthetic error.

A successful roll evaluates the most probable move and alternatives in
descending policy order at 5,000 nodes per child. A 150–300 cp loss
relative to that first move takes priority. If none qualifies, use the
highest-prior 80–149 cp alternative. A hit commits through the normal
memory and retry bookkeeping without a style, plan, repetition, tactical
or quality correction. A miss falls back to the existing selector. The
quality guard retains its 15% alternative floor, losing-position skip and
cooldown, with a 500 cp threshold. This preserves a check on extreme
outliers beyond the schedule without claiming any particular loss is a
piece hang. The original memory run had zero vetoes. It cannot establish
that the former threshold caused zero observed blunders.

The gate counts **all** independently judged losses ≥150 cp, including
natural errors. The permitted 2000 range is 5.5–8.5% inclusive. A scheduled
choice uses a different reference, so an 80–300 cp candidate can be above
or below that range on independent re-evaluation. The audit logs both
values. The guard threshold and changed weights are experimental settings.
They are not literature-derived.

The Gaussian draw retains the previous half-cap standard deviation rule
and now clips at ±1.5 s. On the archived 120-ply memory trajectory, changing
only jitter yielded r ≈ 0.558. A normalized entropy slope of 0.8 gave
r ≈ 0.480 on that trajectory, so all profile configs use 0.8. The clock
gate requires sampled r in [0.40, 0.50] and retains elapsed r > 0.25.
The earlier timing target alone cannot determine a unique distribution.

## Reproduction

Run from the repository root with the Tal and Hikaru 79M checkpoints and
Stockfish 15.1. The reference step is optional. It reads local PGN Mentor
files and the already cached 2000 sample. It does not update the calibration
files. The clock-only replay option never changes the chosen moves.

```sh
python -m tools.style_reference --stockfish /usr/games/stockfish --tal /path/Tal.zip --nakamura /path/Nakamura.zip
python -m tools.verify_distribution --models /path/to/checkpoints --seed 714 --log first.jsonl
python -m tools.verify_distribution --models /path/to/checkpoints --seed 715 --log second.jsonl
python -m tools.verify_distribution --replay --log docs/band-714.jsonl --replicate docs/band-715.jsonl
python -m tools.verify_distribution --replay --log docs/band-714.jsonl --retime clock-only.jsonl
```

The two 120-ply runs use the same positions for old and new decisions
within each pair, following the new move. The baseline uses 06e0820 guard,
timing and memory weights with no scheduled errors. It differs from the
original memory log because the move trajectory differs. Positions outside
the book were tested with normal sitting strength and no clock pressure.
An exploratory run that limited the error check to the shortened shortlist
was stopped before completion and excluded. Both complete full-policy runs
are retained. The second seed was added after the first exceeded the upper
limit, so the pooled result is exploratory. All failed or inconclusive gates
return exit status 1 after the JSON report is printed.

## Paired results

See the [complete checks](band-2000.json) and raw move logs for [714](band-714.jsonl) and [715](band-715.jsonl).

| Seed | Scheduled | Observed ≥150 cp | Observed rate | Complexity-time r |
|---|---:|---:|---:|---:|
| 714 | 8 | 11 | 9.17% | 0.456 |
| 715 | 3 | 7 | 5.83% | 0.526 |
| Pooled | 11 | 18 | 7.50% | 0.491 |

Of 11 scheduled choices, 9 lost at least 150 cp by independent scoring. Another 9 ordinary decisions crossed that threshold. The guard intervened 0 times. A 268 cp loss relative to the policy favorite in run 714 measured 489 cp against the position. The selection window does not cap independent losses.

| Metric | Before | After |
|---|---:|---:|
| Median time, s | 4.73 | 5.28 |
| Correlation | 0.569 | 0.491 |
| Elapsed correlation | 0.564 | 0.485 |
| Mean forced elapsed, s | 0.71 | 0.73 |
| Log-duration Q-Q | 0.998 | 0.969 |
| Blunder rate | 3.33% | 7.50% |
| Accuracy | 74.58% | 71.67% |
| ACPL | 27.64 | 36.74 |
| Eval-change variance, cp² | 3759.97 | 6551.88 |

The next table uses all decisions for timing and quality, move 9 onward for descriptive style and move 17 onward for the proxy checks. Em dashes indicate no eligible observation.

| Metric | Tal before | Tal after | Hikaru before | Hikaru after |
|---|---:|---:|---:|---:|
| Decisions | 120 | 120 | 120 | 120 |
| Median time, s | 4.50 | 4.45 | 4.96 | 6.18 |
| Correlation | 0.611 | 0.493 | 0.534 | 0.487 |
| Blunders | 2.50% | 5.00% | 4.17% | 10.00% |
| Accuracy | 80.00% | 77.50% | 69.17% | 65.83% |
| ACPL | 20.60 | 25.59 | 34.67 | 47.88 |
| Eval-change variance, cp² | 2530.54 | 3569.22 | 4940.94 | 9484.20 |
| Checks | 13.95% | 13.95% | 5.88% | 4.71% |
| Captures | 45.35% | 41.86% | 30.59% | 30.59% |
| Offers | 1.16% | 1.16% | 1.18% | 1.18% |
| Piece in enemy half | 40.70% | 40.70% | 22.35% | 21.18% |
| Kingside pawn advances | 5.81% | 5.81% | 3.53% | 2.35% |
| Pawn defended by pawn | 4.65% | 5.81% | 5.88% | 5.88% |
| Quiet coverage | 43.02% | 45.35% | 47.06% | 47.06% |
| Equal-value captures | 4.65% | 4.65% | 12.94% | 11.76% |
| Rook lifts | 3.49% | 2.33% | 0.00% | 0.00% |
| Under one second | 27.91% | 29.07% | 27.06% | 28.24% |
| Moves 10–15, median s | 4.32 | 6.00 | 5.25 | 6.86 |
| Moves 30–40, median s | 0.63 | 0.26 | 0.79 | 0.72 |
| Median advance move | 14.00 | 14.00 | 16.00 | 14.50 |
| Median lift move | 24.00 | 27.50 | — | — |
| Median endgame entry | 31.00 | 31.00 | 30.00 | 30.00 |
| Proxy attempts | 1/54 | 1/54 | 21/53 | 21/53 |
| Within 30 cp given attempt | 1/1 | 1/1 | 8/21 | 7/21 |
| Style screen | insufficient | insufficient | compatible | outside |

Failed or inconclusive checks include tal style credibility, hikaru style credibility. The harness exits 1. No screen here establishes player identity or a matched human distribution.

### Interpretation

The pooled 7.50% sits in the requested band. Neither profile separately
meets that band. Each standalone seed misses one of the two targets.
Eleven choices out of 240 were scheduled (4.58%). The probability of
rolling an attempt, finding a candidate, and measuring a ≥150 cp error
are three distinct quantities. The 7.50% is the final measured metric.
Neither the joint result nor the zero original vetoes establishes a causal
effect for the guard. Only 16 of 240 decisions changed relative to the
paired baseline. The sample is clustered in five games including partial
games and is too small to establish population-level calibration.

Tal attempted one held-out offer. The single success does not provide a
usable success estimate. Hikaru added quiet coverage in 21/53 decisions
versus 1,645/3,017 from the comparison group. Their rate intervals narrowly
overlap. Only 7/21 attempts stayed within 30 cp versus 944/1,645 for the
comparison group. The soundness intervals narrowly miss (upper 54.63%
versus lower 54.98%). One decision changes that conclusion. With the new
positions Hikaru's capture rate exceeds the archive figure, reversing the
original gap. Keep the 0.55 aggression weight as the control and test
0.50 and 0.60 symmetrically before adopting either change. For Tal the
excess of checks and advanced pieces persists. Verify any reduction in
aggression against both activity and offer rates on unseen positions.

For a timing sensitivity check, replaying the first trajectory with 100
clock seeds (0 through 99) produced mean r 0.465. Only 54 of 100 were in
the requested interval. A passing pooled value does not imply a guarantee
for every 120-ply run.
