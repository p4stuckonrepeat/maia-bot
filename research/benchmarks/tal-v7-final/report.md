# Tal v7 final research: retain frozen ChessDS 150M

**No Tal v7 Final checkpoint was earned.** The selected reference is the
original ChessDS DSC-150M v1 with its official configuration, native
history, and default greedy standalone decoding. No weights or
production services were changed. The 230-game reserve stayed sealed.
This is a research conclusion, not an activation of a new API.

[Reproduce](reproduce.md) · [Measurements and game-level intervals](measurements.json)
· [Data and checkpoints](reference-manifest.json) · [128 verified game records](standalone-games.pgn)
· [Prior v5–v7 evidence](../../V7_FINAL_PRIOR_EVIDENCE.md) · [Isolated standalone setup](../../TAL_V7_STANDALONE.md)

## What was locked before evaluation

The [predeclared selection rule](../../V7_FINAL_PROTOCOL.md) required a
gain of at least 0.005 nats in human-move negative log likelihood (NLL),
a paired 95% interval excluding zero, a corresponding accuracy or
five-turn gain, and independent non-regression and standalone style
checks. There was no post-screen retuning and no model was selected for
the reserve. The screen is held out from the new fits, not a virgin
holdout across the project's history. Upstream pretraining overlap is
unknown.

The common set is the literal first 48 games of the established
Tal-only screen: 1,770 historical turns. Pool coefficients were fitted
only on the first 20 development games (760 turns) and serialized before
screen scoring. The transformer adaptation used one deterministic
post-ply-24 five-turn window from each of 64 separate training games
(320 turns), 20 development games (100 turns), and the qualifying 45 of
the same 48 screen games (225 turns); no backfill. Joined comparisons
require identical game identifier, side/ply, FEN, legal moves and target.
The 48-game full sample and the 225-turn fixed window are different
scopes, never combined into a headline. Phase and consecutive-turn
metrics require adjacent Tal decisions and wholly post-opening windows.
Real scores contain results and legal completed main lines only. No
annotations were used; permission for a suitable historical annotation
corpus was not established.

## Common historical screen and calibration

| Reference | Exact moves (%) | NLL | Paired Δ NLL (95%) | Late triples | Late fives |
| --- | ---: | ---: | ---: | ---: | ---: |
| Frozen DSC 150M | 1,149/1,770 (64.92%) | 0.99606 | reference | 227/967 | 61/880 |
| Official DSC 79M | 1,137/1,770 (64.24%) | 1.02706 | +0.03101 [+0.0111, +0.0503] | 210/967 | 63/880 |
| v6 internal depth-8 | 1,161/1,770 (65.59%) | 0.98728 | -0.00878 [-0.0151, -0.0018] | 232/967 | 65/880 |
| Prior v7 pairs | 1,148/1,770 (64.86%) | 0.99460 | -0.00146 [-0.0036, +0.0006] | 230/967 | 62/880 |
| Official Maia3 23M | 1,077/1,770 (60.85%) | 1.19165 | +0.19559 [+0.1621, +0.2275] | 166/967 | 35/880 |

Paired 95% intervals are game-bootstrap intervals. The separate event/site/year sensitivity and exact-move intervals are in the measurements. The policy-style guards below use the same positions and are not estimates of actual attacking intent.

| Reference | Correct when in check | Exact endgame | Pressure matches / historic positives | Pressure false positives / historic negatives | Quiet preparation matches / historic positives | Immediate exposure flags |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen DSC 150M | 93/114 | 336/524 | 24/36 | 6/476 | 4/7 | 7/512 |
| Official DSC 79M | 90/114 | 338/524 | 22/36 | 7/476 | 3/7 | 9/512 |
| v6 internal depth-8 | 94/114 | 336/524 | 23/36 | 8/476 | 4/7 | 8/512 |
| Prior v7 pairs | 93/114 | 337/524 | 22/36 | 7/476 | 4/7 | 7/512 |
| Official Maia3 23M | 84/114 | 307/524 | 25/36 | 8/476 | 4/7 | 4/512 |

These pressure labels use an immediate increase in king pressure on non-check middlegame boards. Quiet preparation is its quiet noncapture, noncheck subset. Immediate exposure means a possible two-point moved-piece loss after best instant recapture; it is not a verdict on sacrifice or compensation. The predictive false-positive denominator is historical negatives, not only positions where a genuine attack is viable.

**v6 was the best likelihood comparator on this 48-game screen**, with
0.00878 nats lower NLL (game-paired 95% −0.01511 to −0.00181;
event-cluster 95% −0.01551 to −0.00288). It picked 12 more exact moves
(+0.68 pp, game 95% −0.27 to +1.58 pp), but **11 of the 12 net wins
were in opening-labelled positions**. After opening, it was 653/1,057
vs 652/1,057 (game 95% −1.03 to +1.12 pp), with a likelihood interval
crossing zero. Its later triples (+5) and fives (+4) were uncertain and
earlier independent v7 screens had shown regressions in both. The
closed-loop style checks below did not show that v6 reliably timed or
sustained attacks more like Tal, and same-board pressure false positives
increased. v6 merits keeping as a likelihood reference, not using as a
replacement on this evidence.

The v6 arm is the exact depth-8/rank-8 research adapter, not an inference
about the live v6 process. Prior v7 uses its frozen causally eligible
paired feature policy. Where shown, official DSC-79M controls scale
within DSC. The [official Maia3 23M weights](https://huggingface.co/UofTCSSLab/Maia3-23M)
and [author implementation](https://github.com/CSSLab/maia3) are an
alternative pretrained reference, not a Tal fit. Both foundations get
the same historical board, legal support and numerical player/opponent
rating; Maia3's Lichess-rated training and ChessDS's FIDE conditioning
are not exchangeable. Maia3 scored −4.07 pp exact (game-paired 95% −5.90 to −2.17 pp)
against 150M and also had worse post-opening NLL. DSC-79M's exact
difference was uncertain but its likelihood was worse. Training corpora,
parameter counts and native history rules differ, so this is not a
controlled architecture ranking.
These models are policy-only here: no engine search, forced attacking
move, or arbitrary current-game advice.

## Hypothesis 1: change the objective and where learning happens

A rank-4 branch changes query/key/value and attention output **inside**
the last transformer block, not by nudging an external list of moves.
It sees current activations and only preceding queried Tal positions.
The frozen base and legal word order were checked at zero delta.
Matched single-turn cross entropy with a small frozen-policy penalty
was compared with a loss on three overlapping three-turn prefixes and
the entire five-turn sequence. A gate-off ablation removed both current
and historical components. A materially different loss upweighted the
worst turn instead of the product-like sequence loss. The two primary
objectives used seeds 851 and 991; the redesigned loss used seed 851.

All arms scored **137/225 exact, 24/135 triples and 1/45 five-turn
windows**. After excluding 12-ply shared openings and fitting-board
matches, all arms still tied at **130/210**, **24/126** and **1/42**.
Both 991 fits changed one wrong move to a different wrong move.
Compared to the matching single-turn likelihood fits, the sequence
effect on NLL was only −0.000023 and −0.000076, and both game-paired
intervals included zero. Compared with frozen 150M, the stronger
sequence seed gained 0.000331 nats (95% delta **−0.001200 to +0.000553**),
under one fifteenth of the practical target. All saved weights and
replayed top decisions were verified on restore.

On sampled first batches, the sequence gradient was about 4–18% of
the ordinary gradient and mostly aligned with it (cosine .51–.78).
The worst-turn loss raised that ratio to about 36–54% and doubled the
centered legal logit movement to .0264, yet improved no exact choice or
streak. This is inconsistent with a disconnected branch. This particular
objective, low-capacity change and narrow data did not learn a different,
better policy. It does not show that stronger true sequence supervision
cannot work. Historical forced-prefix streaks are not free-running play.

For comparison, on those **exact same 225 turns** (using the full
screen's stricter phase classifier for the streak columns):

| Policy | Exact | NLL | Late triples | Late fives |
| --- | ---: | ---: | ---: | ---: |
| Frozen DSC 150M | 137/225 | 1.13441 | 21/106 | 1/33 |
| Official DSC 79M | 137/225 | 1.12193 | 22/106 | 2/33 |
| v6 internal depth-8 | 139/225 | 1.13183 | 23/106 | 2/33 |
| Prior v7 pairs | 138/225 | 1.12902 | 21/106 | 1/33 |
| Official Maia3 23M | 125/225 | 1.39397 | 20/106 | 2/33 |
| Sequence seed 851 | 137/225 | 1.13421 | 21/106 | 1/33 |
| Sequence seed 991 | 137/225 | 1.13407 | 21/106 | 1/33 |
| Worst-turn seed 851 | 137/225 | 1.13426 | 21/106 | 1/33 |

## Hypothesis 2: combine independent frozen probabilities

Rather than another weak additive residual, compare temperature-only
calibration, global posterior mixture and a phase/uncertainty/disagreement
gate. Every mixture leaves at least 55% of the probability mass with the
original 150M. The original, v6, prior v7 and 79M distributions are
aligned on the same legal support; Maia3 is an independent screen-only
comparison, not a late addition to the fitting features.

| Candidate | Exact | NLL | Paired Δ NLL (95%) | Brier | Late triples | Late fives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Frozen DSC 150M | 1,149/1,770 | 0.99606 | reference | 0.46321 | 227/967 | 61/880 |
| Temperature | 1,149/1,770 | 0.99596 | -0.00010 [-0.0034, +0.0032] | 0.46372 | 227/967 | 61/880 |
| Global pool | 1,156/1,770 | 0.98913 | -0.00693 [-0.0101, -0.0036] | 0.46135 | 230/967 | 62/880 |
| Gated pool | 1,156/1,770 | 0.98913 | -0.00693 [-0.0101, -0.0036] | 0.46135 | 230/967 | 62/880 |

The global pool changed **36** top picks and its exact difference was **+0.40 pp** (paired 95% [-0.12, +0.95] pp). An arm cannot advance on probability quality alone.

Both mixtures improved likelihood by about **0.00693 nats** and also
improved Brier score. This is a real probability-quality result, not a
decision improvement that meets the bar: +0.40 pp exact and +0.11 pp late
fives miss the predeclared +0.5/+1.0 thresholds. The fitted
phase/disagreement coefficients were effectively zero, and both
mixtures reached the same mixture bound. There was no reason to spend
the reserve on a posterior calibration improvement or to claim it would
improve standalone gameplay.

## Mechanism: real sensitivity to history, not a demonstrated attack circuit

The [ChessDS author implementation](https://github.com/ChessDS/chessds-dsc)
and [ChessDS model card](https://huggingface.co/ChessDS/DSC-150M/tree/v1)
motivate a native-token control rather than an externally invented
history feature. The [Chessformer architecture paper](https://openreview.net/forum?id=2ltBRzEHyd)
motivates probing spatial relationships at matched widths, not inferring
player identity from a hidden token. These official interfaces provide
rating and history context; we did not find an exposed Tal-specific
player identifier on the officially loaded 150M v1 or Maia3 23M policy.
This experiment tests imported information and signatures in completed
game trajectories, not a causal account of a player's thoughts.

The four-player completed-trajectory analysis used 360/150/172 anchors
across 120/51/58 games from the existing event-separated representation
cohort. Fixed equal-width spatial pooling from blocks 4/8/12/16 augments
a controlled current-position ridge probe. Against a normalized MSE of
1.04378, the block-4 features reduce error by 0.02165 (game-paired
95% **−0.04018 to −0.00685**). Later blocks' decreases, 0.00816–0.01301,
have intervals crossing zero. This is exploratory, without multiplicity
correction; it shows some incremental future-trajectory information,
not an isolated ability to imitate Tal. Board-control targets cover
pawn structure, pressure, mobility, king vulnerability and the
positions in which retaining initiative is observable. Piece lineage
and player identity failed the earlier out-of-event policy gate.

Removing native history on the same legal board (explicit repetition
unchanged) changed **77/172** greedy picks and increased historical
NLL by **0.747** nats (paired 95% **+0.571 to +0.921**). That intervention
simultaneously removes move planes and changes the native history-count
embedding; it is not an isolated long-plan ablation. On 48 matched
anchors, transplanting only the opponent king-ring representation was
less disruptive than an equal-count set of distant squares at blocks
4 and 12 (TV .036 vs .059, and .016 vs .089 respectively). The partial
swaps may be off manifold. They do not establish an attack-specific
circuit or that the model recalls a human strategic intention. The
useful conclusion is to preserve native history rather than replace it
with a generic learned history window.

## Independent standalone style check

Revalidated 96 existing games against pinned PGNs and generated 32 new
ones. **16 openings × both colors × 4 policies**, Stockfish 17.1 fixed
600 nodes, no model-side search, 240-ply cap. Four added opening families
were Alekhine, Benoni, Grünfeld and Trompowsky. All 128 trajectories were
legally replayed and adjudicated; 127 naturally or claimably terminated,
one remained capped, and is not counted as a draw. Historical reference:
126 scored Tal games against different opposition. Numbers below are
behavioral descriptions, not an Elo comparison.

| Policy | W–D–L (+cap) | Strict launch | Coherent after three replies | Quiet and coherent | Endgame decline when choice exists |
| --- | ---: | ---: | ---: | ---: | ---: |
| Historical Tal | — | 45/1,193 | 6/45 | 1/45 | 281/346 |
| Frozen 150M | 12–15–5 | 20/480 | 2/20 | 0/20 | 117/150 |
| v6 internal | 15–11–6 | 20/433 | 3/20 | 0/20 | 213/263 |
| Prior v7 pairs | 14–14–4 | 17/460 | 2/17 | 0/17 | 158/197 |
| 150M sampling T=.45 | 10–11–10 (+1) | 21/464 | 1/21 | 0/21 | 180/218 |

The median launch move was 25 / 25.5 / 28 / 24 for the four arms in
table order. All launch-rate comparisons with frozen 150M include zero
under opening-paired bootstrap. The v6 difference in coherent launches
was +5 pp (95% −10.0 to +19.0 pp); its extra wins are not evidence of
historic resemblance. None of the four policies replicated the rare
strict quiet preparations in the historical reference. A sustained
two-point deficit with coherent pressure had no qualifying cases in
these samples. Declining a legal geometric attack is a restraint proxy,
not human intent; defensive opportunities, sacrificed material and
delayed retaliations remain underpowered. No tested adaptation passed
the historical gate, so no additional played-game claim is made for
those newly trained arms.

## Failure analysis and final disposition

- **Supervision:** Earlier strict quiet sustained attacks had only
  13/13,914 eligible training decisions. Dense intermediate outcomes
  helped coverage but were not player-specific. Same-board preference
  labels changed with search depth, and engine loss alone is not ability
  to recognize a defender's practical difficulty or lasting compensation.
- **Representation and architecture:** Earlier ordered representations
  trailed simple context, and correct Tal ID could be worse than shuffled.
  Layer probes do not license a new player head. The last-block
  training and frozen-posterior experiments were distinct responses:
  the former tests objective/placement and the latter tests complementarity
  without training another stylistic correction. Where meaningful
  gains did not replicate, less adaptation was the better decision.
- **Generalization and uncertainty:** The broader sample includes games
  not used for these fits, while the strict window audit excludes known
  fitting boards and 12-ply openings. This cannot exclude unknown
  pretraining overlap. Report game-paired intervals for historical moves,
  same-event sensitivity where available, and opening-paired intervals
  for gameplay; do not treat plies or seeds as independent replicates.
  Soundness, plan revision, defensive difficulty and Tal's actual
  intentions are not identifiable from a single observed trajectory.
- **Compute:** No GPU/paid training. We completed the bounded CPU study
  of two policy hypotheses, two primary seeds, one objective redesign,
  four layer probes and the fixed standalone suite. This is not a
  full-model training sweep or a claim that the hardware cannot run any
  further job. The research stopped at the predeclared experimental
  budget because no candidate merited final validation.
- **Release:** Pin the existing CC BY 4.0 ChessDS checkpoint/config and
  preserve attribution. No new Tal-specific checkpoint is promoted.
  Verified local real-model HTTP play, both colors, token enforcement,
  persistence, and 95 bitwise legal probability comparisons. Peak RSS
  in that smoke run was about 854 MiB; this is not a production SLA.
  The branch carries the reproducible source, tests, frozen run control,
  dataset fingerprints, model links, negative findings and gameplay
  evidence. v6 and other deployments are untouched. No public URL was
  created or validated in this research cycle.
