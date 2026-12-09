# Tal v6 offline baseline: strength, style, and repeatability

**No change to the model, book, live APIs or deployments.** This is an
independent measurement framework and a small baseline, not a human Elo
rating or a release recommendation. The exact Tal Maia3-79M asset was
loaded and verified. Raw and styled arms use that **same Tal checkpoint**:
“raw” means without the repertoire lookup and extra style reweighting,
not untrained Maia, ChessDS or an engine-assisted Tal.

## Which v6?

The [completed-review/API v6.0.1 reference](https://github.com/p4stuckonrepeat/maia-bot/tree/95d191560f30cdc5102c0cea7775adf5281c19e7)
and the [v6.1.0 API source](https://github.com/p4stuckonrepeat/maia-bot/tree/70734995953ee3f04c868ddb83adc362c857c179)
pin the same Tal v2 Maia3-79M release and use the same engine, style and
book bytes in the default Maia backend. The optional ChessDS backend
in v6.1.0 is a separate model and wasn't tested. The deterministic
completed-review arm reproduces v6.0.1; the stochastic master practice
and ordinary position-study rules are shared by the default Maia
paths checked here. This pins source behavior, not an assertion about
which process is currently running anywhere. The actual-model parity
test runs original inference/style offline, not through an API or a
client. [Exact asset and mode mapping](model-provenance.md).

## Historical resemblance (same boards)

| Cohort | Games / Tal decisions | Raw Tal Maia | v6 style alone | v6 style + original book | Out-of-book raw / styled |
| --- | ---: | ---: | ---: | ---: | ---: |
| Authenticated nonreserve screen | 7 / 89 | 50/89 | 50/89 | 63/89 | 31/54 · 31/54 |
| Authenticated nonreserve dev sensitivity | 15 / 185 | 110/185 | 109/185 | 127/185 | 60/108 · 60/108 |
| External early-career wins | 16 / 210 | 132/210 | 123/210 | 128/210 | 121/189 · 112/189 |

The two authenticated cohorts intersect the original v2 **test** split,
exclude the 59 games in the published v2 benchmark, and use separate
Phase5 nonreserve roles. The Phase5 development slice is a sensitivity
check, not a newly sealed final test. Exact counts and interval units are
per completed game. In the first cohort the **13 net extra matches**
from the book were all on book-known positions. The style-alone exact
change was 0.00 pp (game-bootstrap 95% −2.91 to +3.57 pp).
The development cohort's style-alone change was −0.54 pp (95% −3.78 to
+2.65 pp). Its out-of-book exact and streak results tied: 60/108 moves,
9/62 three-turn windows, and 0/19 five-turn windows.

The external archive is a different provider and was screened against
the known original archive for whole-game/likely alias leakage. **All
16 sampled games were Tal wins from 1949–59;** this is a strong
selection limitation and the results are not a career-wide estimate.
There, the style layer scored **−4.76 pp outside the book** (game-paired
95% −8.54 to −0.58 pp). The drop was concentrated in middlegames:
45/80 vs raw 53/80; endgames 28/50 vs raw 29/50; openings tied at 50/80
without the book. Late out-of-book triples fell from **22/75 to 12/75**
and fives from **6/24 to 2/24**. The styled policy chose more moves that
raised pressure (27 vs Tal's 20 on those out-of-book boards), not more
of the decisions Tal actually played. Immediate pressure and quiet
pressure are board-geometric proxies; neither proves plan recognition.
Matched peer score-only controls did not yield adequate common support.

Raw native negative log likelihood was 1.108, 1.176 and 1.161 nats,
respectively. NLL is not computed for deterministic review or its
truncated scores: a forced one-hot pick (or an artificial floor on
excluded moves) is not evidence of good probability calibration. See
[historical definitions, streak logic and limitations](historical.md).

## Tactical decisions and defense

Picks were finalized before Stockfish adjudication. It evaluated fixed
alternatives and local defensive replies at 3,000 and 15,000 nodes
with depth caps 10/14. It did **not** participate in Tal decisions. Regret
means restricted, bounded centipawn loss to the best evaluated option,
not a definitive tactical verdict.

| Main sample | Exact: raw / v6 book-free / v6 review | Mean high-budget regret, raw / v6 review | Paired raw minus v6 regret (95%) |
| --- | ---: | ---: | ---: |
| Authenticated: 10 decisions, 6 contributing games | 5 / 5 / 7 | 80.9 / 64.7 cp | +16.2 [−20.2, +64.4] cp |
| External: 23 decisions, 16 games | 15 / 14 / 14 | 26.3 / 24.1 cp | +2.13 [−23.08, +30.85] cp |

Book use explains both net exact gains in the first tactical sample.
All three model arms lost at least 150 cp on the same one-of-ten
main positions at both budgets. The external sample had 12/23 v6
evaluations reported with search bounds, which further limits
interpretation of its point regret. The 10 authenticated defensive proxy
cases gave identical moves, eight exact and no both-budget 150 cp
losses. External defensive proxies favored v6 by one exact move
(10/12 vs 9/12), not reliable evidence. Only two historical
intermediate-recapture cases in the first data and one in the external
data qualified; v6 matched 2/2 and 0/1 respectively, the same as raw.
No stable compensated-sacrifice case met the four-/six-ply and both-budget
criteria. Those bins remain **unsupported**, not model successes or
failures. A future benchmark should build more adjudicated events
with hard-negative quiet alternatives and follow actual defensive
responses beyond a single best line.

[Authenticated measurements](evidence/tactical_authenticated.json) ·
[External measurements](evidence/tactical_external.json)

The separate observed-continuation audit extends the checkpoint to
**2, 4, 8 and 16 plies** after each fixed historical decision, using the
actual game and censoring short continuations. At 16 plies, eligible
nonbook middlegame anchors were 27 screen / 56 dev / 47 external. There
were 0 / 2 / 1 persistent pressure gains and 4 / 3 / 3 sustained
two-point material deficits, but **zero pressure-plus-deficit cases**
under the predeclared conjunction. Only one 16-ply quiet delayed
preparation qualified (external); raw predicted it and styled v6 did
not. These are descriptive realized trajectories, not counterfactual
proof of soundness or evidence that v6 cannot sacrifice. [Screen](evidence/continuation-screen.json)
· [Dev sensitivity](evidence/continuation-dev.json) · [External](evidence/continuation-external.json).

## Same-position back/forward consistency

Replayed **22 anchors across 7 completed games** with the same full
history, visiting other moves in between. Clearing the memoized
inference and reconstructing the board changed **zero** review picks
or underlying sampled distributions. Reusing an explicit choice
seed also changed **zero** sampled moves. In ordinary study, however,
two independent draws from *unchanged* weights differ about **54%** of
the time on the nine out-of-book anchors (game-bootstrap 95% **35–77%**).
Across all 22 anchors, including deterministic book entries, study
disagreement is about 22%; master practice is about 51%. Dropping
history while keeping the same FEN changed the **raw** top move on
2/22. Those observations distinguish deliberate sampling from changing
inputs. They neither diagnose a particular phone session nor say
which recommendation is a blunder. [Repeatability evidence](evidence/decision-repeatability.json).

## Complete standalone games and strength anchors

| Tal policy and opponent | Openings × colors | W–D–L (+caps) | All-fixture score bounds |
| --- | ---: | ---: | ---: |
| Master practice, seed 6083 vs 150 nodes | 4 × 2 | 1–2–3 (+2) | 25.00%–50.00% |
| Greedy same practice weights vs 150 | 4 × 2 | 7–1–0 (+0) | 93.75%–93.75% |
| Master practice, seed 19191 vs 150 nodes | 4 × 2 | 5–0–2 (+1) | 62.50%–75.00% |
| Master practice, seed 6083 vs 600 nodes | 6 × 2 | 0–3–8 (+1) | 12.50%–20.83% |
| Greedy same practice weights vs 600 | 6 × 2 | 3–3–5 (+1) | 37.50%–45.83% |

The **48** model trajectories were replay-verified; **43** reached a
terminal result and **five** hit the 200-ply cap. Selecting the highest
weight rather than sampling **changed only decoding** (same model,
book, style, settings and starting boards). The observed score difference
was +43.75 to +68.75 pp at 150 nodes and +16.67 to +33.33 pp at 600
nodes, after considering all possible outcomes of capped games. The
opening-cluster resampled envelope was +25.0 to +93.75 pp at 150 but
−16.67 to +62.50 pp at 600; the stronger comparison remains uncertain.
The second 150-node sampling seed scored **62.5–75.0%**, well above
the first seed's 25–50%. Don't treat the first sampled score as a stable
strength estimate. Near-identical quiet pressure rates at 600 and lower
quiet pressure for greedy at 150 are not a demonstrated style gain.

An engine-independent replay also recovered **all 33** sampled moves
on fixed probe boards from completed sampled games (11 at 150, 22 at
600). A subsequent offline referee review of those fixed boards found
mean greedy advantages of +51.9 and +9.8 cp; both opening-cluster
intervals included zero (−3.3 to +118.2 and −7.7 to +25.1). This is
a separate small same-position check, not an instrument for upgrading
Tal or evidence that every varied move is worse.

[150 paired](evidence/paired-decoding-150.json) · [600 paired](evidence/paired-decoding-600.json)
· [150 decision audit](evidence/decision-audit-150.json) · [600 decision audit](evidence/decision-audit-600.json)

Stockfish only responded as the external opponent in these games. Both
anchors used the identical Stockfish 17.1 binary and one thread, same
hash size and fresh search game per move. Head-to-head on the four shared
opening pairs, 600 nodes scored **5 wins, 0 draws, 1 loss, 2 caps**
against 150, for **62.5–87.5%** of all possible game points. That
is a small operational calibration, not a human rating. Cluster
uncertainty is broad and unfinished results are not assigned a draw.
The master action sampling seed is fixed per opening/color/turn.
No post-hoc starting-position changes were made.

## What this establishes, and what it does not

The book is useful for reproducing recorded openings. Current style
weights increased some pressure signals without reliable tactical
benefit, and harmed exact and sequential resemblance in the curated
external sample. Results do not support increasing aggression
globally or advertising a 2,500 human Elo. For a future candidate,
keep book, stochastic decoding, and style as separable ablations;
compare complete games and known safe defensive alternatives, not only
engine wins or hit rates. Do not select or refit on the evidence exposed
here. Final reserve and original checkpoint remain unchanged.

This cycle used bounded CPU workloads only; no training was performed.
The chief limits are incomplete coverage of compensation and
zwischenzugs, correlated positions, small opening clusters, shallow
oracle budgets, biased external sampling, and unknown upstream
pretraining membership. Tactical choices and historical forecasts are
conditioned on recorded move prefixes, unlike full played trajectories.
[Reproduce](reproduce.md) · [Artifact manifest](evidence/manifest.json) ·
[Automated checks](../../.github/workflows/tal-v6-independent-eval-tests.yml)
