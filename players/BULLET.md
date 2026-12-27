# Caruana Bullet

The Bullet practice preset uses two small networks trained from scratch
to predict Caruana's moves. Both score legal moves with two hidden layers
of 96 and 48 units and ReLU activations. Neither uses teacher scores or
pretrained weights. During play the selector also uses a soft opening prior
and the existing Leela-derived Caruana network. No external engine runs.
The existing pace model controls timing.

## Bullet revision 39 — shared Toby and selective replies

Both live selectors can request the same serialized Toby worker. Only two
requests can be outstanding, with a board snapshot and deadline for each.
Toby still has a 65% share in both policy blends on ordinary eligible turns.
The budget is 3.5% of the clock up to 650 ms. If the worker misses its
deadline the live selector can still use the full local review. A configured
Toby service no longer drops to the three-second review for overlapping turns.
The maximum wait for a selector increased to 2.8 seconds, still bounded by
the clock. This favors consistent review over raw throughput.

Run `PYTHONPATH=.:players TOBY_DIR=/path/to/worker python players/audit_bullet_overlap.py`
for a synthetic local concurrency check using 18 different middlegames at
40 seconds. In one paired run Toby contributed to 18/18 decisions vs 9/18
in v38. In bursts of six it contributed to 18/18 vs 3/18. These counts
depend on CPU contention. The slowest burst reply increased from 481 ms
to 2.69 seconds. These timings exclude the network.

Previews commit to one intended move across plausible triggers. Competing
recaptures in the middlegame, quiet retreats, and individual table-selected
maneuvers wait for the real turn. Quiet pawn advances and king approaches
require agreement across multiple branches. Longer chains are reserved for
concrete exchanges, forced replies and promotions.

On the same 360-position endgame audit as v38, 49 positions had a preview,
nine had two replies available and none had three. All 186 suggestions
replayed legally. This measures selectivity, not perceived realism or Elo.

## Bullet revision 38 — consecutive prepared replies

Practice client 5.11.0 requests up to two replies, or three with at most
seven pieces or a recognized clock at ten seconds or less. The optional
`plan_depth` on `/premoves` defaults to one. Each `next` branch is relative
to the board after both the trigger and the suggested move. The client
replays legal moves before accepting a branch and checks the actual board
at each step. The practice user still plays each move manually.

After the usual first preview, the server checks at most 24 more opponent
moves breadth first. It uses forced replies, screened direct recaptures and
the existing ending rules. It yields to live move requests. Extra levels
use no additional model inference. The plan cache separates depth and history.

The seeded 360-position audit below found at least one branch of two or
more replies in 119 positions and three in 112. All 1,495 replies across
the trees replayed legally. This measures available branches, not how
often an opponent actually follows them.

## Bullet revision 37 — conditional endgame replies

The practice planner checks up to three likely computer moves. After each
trigger it can use the existing three-piece tables to find a unique fastest
conversion, a winning promotion or a necessary draw. With up to seven pieces
it checks for immediate mate, forced moves, safe simplifications and promotion
threats. The regular move selector and Toby eligibility are unchanged.
Extension 5.10.0 recognizes the new conversion and promotion labels.

Run `python players/audit_bullet_premoves.py` for 60 generated legal positions
per row with alternating colors. Counts measure positions with at least one
prepared line. They do not measure how often a computer plays the trigger.

| Material in addition to kings | v36 | v37 |
| --- | ---: | ---: |
| Own queen | 0 | 34 |
| Own rook | 2 | 48 |
| Own pawn | 4 | 33 |
| Opposing pawn | 0 | 6 |
| Pawn each | 3 | 9 |
| Rook each and own pawn | 10 | 10 |

Only the supported three-piece positions have table-backed outcome checks.
Complicated races can still require a fresh move request.

## Bullet selector revision 32

The image build sets ONNX Runtime's MatMulNBits accuracy_level to 4
on Toby's 155 quantized projections. This enables dynamic 8-bit
activations on supported CPUs. The pinned weights, block scales and
policy heads are unchanged. Lower precision can change move probabilities.

The worker starts alongside the local policies on eligible turns from
six seconds remaining. It gets 3.5% of the clock up to 400 ms, including
the overlapping work. Local review continues if Toby misses the deadline.
Each result belongs to one turn. Check evasions, low clocks and speculative
replies continue without Toby. The isolated board passes both actual
clocks. The Bullet board compresses long pacing targets, accounting for
time already spent computing the move.

### Local latency checks

With 18 constructed middlegames and both colors at 30 versus 35 seconds,
the warm worker median changed from 878 to 185 ms. The top move agreed
on 36/36 positions. Mean total variation distance was .0105. Run from
the repository root with separate original and optimized worker directories
containing worker.mjs, dependencies, encoder and models.

```sh
PYTHONPATH=. python players/audit_toby_runtime.py ORIGINAL_DIR OPTIMIZED_DIR
```

With the same 18 FENs as supplied, seed 32, a 60-second base and 45 versus
32 seconds remaining, median local Players.pick time changed from 1075 to
454 ms. Including the board pacing target (maximum of target and measured
computation), median changed from 1141 to 490 ms and p95 from 1848 to
559 ms. Both versions used Toby on all 18 turns. These checks exclude
cold startup and network delay. They do not measure playing strength.

## Bullet selector revision 31

The Fly practice service runs the official [Toby 2.1 JavaScript port](https://github.com/Yosha87/Toby/tree/868cdbba26e4568732ac3a828548c8e902a2048a/js)
and its 8-bit ONNX body and policy heads locally in a separate Node process.
The installer pins the source, dependencies and model checksums. Toby is
AGPL-3.0 and its modified Leela BT4 network B is GPL-3.0-or-later.
See [Toby's notices](https://github.com/Yosha87/Toby) for attribution.
No board is sent to a third party. The value inputs are masked and there
is no Stockfish executable. This uses Toby's neural policy only.

Starting at ply 16 with over 12 pieces and at least 10 seconds remaining,
ordinary practice turns outside check can use Toby's legal distribution.
The two inputs to Caruana's shortlist and review each mix 65% Toby with
35% of the original policy. This is a design choice, not a measured
optimum. Tactical review and the final temperature still apply. The model
assumes two 2700 Lichess Bullet players, zero increment and equal clocks
when the opponent clock is unknown. A missing own clock uses the existing
practice estimate. The worker waits at most 6% of the remaining clock,
capped at 1.6 seconds. Slow or invalid responses revert to v30. Previews
never use Toby. The service reports worker availability in health and
whether a prediction was obtained in the Bullet reply.

## Bullet selector revision 30

Ordinary middlegame draws use the [Toby 2.1](https://github.com/Yosha87/Toby)
Bullet temperature of 1.2. This changes relative odds while keeping excluded
moves at zero. Prepared replies, check evasions and proven mating lines
bypass this change. Toby is an offline reference only.

At over three through ten seconds, eligible middlegame reviews can
expand to five moves. A log-linear fit to Toby's network at eight seconds
ranks additional options until the list covers 85% of predicted mass or
the next option has less than 3.5% support. New candidates must pass
material, mate and reversal checks before entering normal review.

Use --fit with SciPy to reproduce the three coefficients on the original
36 boards. Use --variants separately to generate 36 related boards by
playing four seeded quiet moves. The audit skips boards where Toby
reports less than 80% of its probability, including five variants where
its twelve listed moves were insufficient. The remaining 31 variants
averaged 96.2% coverage. Against v29, the mean excluded Toby probability
fell from 38.9% to 22.5% on the fitting boards and 47.4% to 34.8% on
those variants. Mean total variation distance on variants fell from
.495 to .400. These estimates condition on reported moves.
The variants share starting positions with the fit. Neither sample
establishes playing strength. More candidates can add inference time.

To compare with revision 29, extract Toby Linux Light 2.1 without its
Stockfish directory and run from the repository root.

```sh
baseline=$(mktemp -d)
git show 1f726c4:players/src/bullet_search.py > "$baseline/bullet_search.py"
git show 1f726c4:players/src/bullet_plans.py > "$baseline/bullet_plans.py"
python players/audit_bullet_toby.py /path/to/Toby/toby "$baseline"
```

The audit uses 36 constructed middlegames at eight seconds for both sides
with a 60-second base and 2700 Lichess Bullet ratings. It estimates Toby's
sampling distribution from its reported moves using the documented draw
temperature. This measures similarity to another model, not human error
rates or strength.

## Bullet selector revision 29

Revision 28 tried to preserve an attractive alternative after the shortlist
had already excluded many such moves. Even when a move survived, its small
reviewed weight limited how often it could be played.

In a confirmed middlegame turn with over three seconds left, Bullet can
now review one additional idea from the fast move model. It must have at
least 4% support, give check, capture or pursue a recognizable goal, and
pass the mate and material checks. This adds at most one candidate to an
existing batch. Previews and check evasions keep their existing budgets.

When a plausible idea trails on review, the selector mixes in some of
the original move probabilities. The effect increases under pressure and
tapers for near ties and large losses. It gives no extra weight to moves
already rejected, obvious reversals or moves that drop more than a pawn
according to the local material check. The final tactical safeguards
still apply. No turn is designated as a mistake.

### Constructed positions

These are mean probabilities across 18 middlegame setups with each side
to move at 8 and 30 seconds. Both versions use the same reference values
from the expanded shortlist. The gap is measured from the highest estimated
score there, on the bundled network's 0 to 1 scale.

| Minimum score gap | v28 | v29 |
| --- | ---: | ---: |
| 0.04 | 10.4% | 15.4% |
| 0.08 | 1.7% | 5.8% |
| 0.12 | 0.0% | 1.7% |

For example, in the second setup with White to move and eight seconds
left, the premature central break e4 went from zero probability to 7.6%.
Neither version assigned probability to a move flagged as losing two
or more material points in this sample. The positions are development
probes with no history. These figures do not measure actual game accuracy,
Elo, or the frequency of annotated mistakes. Playing more speculative
ideas can cost strength.

Run from the repository root with the player dependencies installed.

```sh
baseline=$(mktemp -d)
git show 89bb58f:players/src/bullet_search.py > "$baseline/bullet_search.py"
git show 89bb58f:players/src/bullet_plans.py > "$baseline/bullet_plans.py"
python players/audit_bullet_choices.py "$baseline"
```

## Bullet selector revision 28

A move can look attractive before calculation even if review later finds
a stronger opportunity. In reviewed middlegames, when the favorite also
has the highest expected score, the selector can retain more of one
alternative's initial support. It compares the position and recent-move
policies with the reviewed odds. Time pressure and disagreement increase
the influence of the first impression.

The alternative must already have positive weight, be a capture, check
or recognizable plan, and pass the material check. The estimated score
gap must be between .04 and .18, with an alternative score of at least
.38 and a best score of at least .48. These scores are estimates from
the bundled network. The adjustment cannot more than triple the move's
weight or put it ahead of the leader at this step. Tactical warnings
and promotion defense still apply afterward.

Below 15 seconds, a proven checking mate in two competes with the ordinary
selection if both models rank its first move outside their top two.
Each additional candidate ahead of that check reduces its chance of
recognition as the clock runs down. The proof still covers every legal
reply. Immediate mates, check evasions, exact endings and speculative
previews retain their previous behavior. These coefficients are design
choices. They do not enforce an error rate per game.

### Constructed positions with the bundled networks

* `r2q1rk1/pp1bbppp/2n1pn2/2pp4/3P4/2PBPN2/PP1N1PPP/R1BQR1K1 b - - 0 12`
  With eight seconds left, ...c4 attacks the bishop on d3 while giving
  up some of the opportunity the model sees in ...Qc7. Its probability
  rose from 12% to 23%.
* `5r1k/pp4pp/7N/8/2Q5/8/PPP2PPP/R5K1 w - - 0 25`
  v27 always played Qg8+ Rxg8 Nf7#. v28 assigns Qg8+ 100%, 79% and
  61% at 30, 8 and 2 seconds respectively. The other choice is Nf7+.

These are probabilities for individual test positions. Missing a win
can cost points. Overall strength and game review labels are unmeasured.

## Bullet selector revision 27

The position policy helps build the shortlist and contributes to several
later decisions. In v26 it supplied the final quiet vote by itself apart
from route adjustments. This could reinforce its favorite even when the
recent-move model preferred another playable plan.

The v27 quiet vote compares both models across the same material-checked
alternatives, including the existing taper for score differences. A
secondary move can gain weight from their geometric mean when it serves
a recognizable purpose such as developing, defending a piece, covering
a knight entry or occupying an open file. It needs at least 2% position
and 4% context support. Its vote before normalization can at most double
and cannot overtake the original leader's vote at this step. When neither
a plan nor much model support is present (below 12% position and 4%
context), the geometric mean can reduce the secondary vote. These cutoffs
are engineering choices. The rule cannot identify every subtle plan.
Reducing a weak choice can sometimes raise the favorite's probability.

This applies to reviewed quiet middlegame choices above ten seconds.
Checks, captures, promotions, excluded moves and previews do not
participate. The model weights and API format are unchanged.

### Constructed position checks

With the bundled networks, no history and 30 seconds remaining,
the final distribution changed in these two examples.

* `r1bq1rk1/pp2ppbp/2np1np1/2p5/2P1P3/2NP1N2/PP3PPP/R1BQKB1R w KQ - 0 10`
  Be2 fell from 71.5% to 63.6%. Covering g4 with h3 rose from 17.8% to 26.0%.
* `r2q1rk1/pp2bppp/2n1pn2/3p4/3P4/2N1PN2/PP1QBPPP/R4RK1 w - - 0 14`
  Rfc1 rose from 16.0% to 24.7% and g3 fell from 12.2% to 5.3%.

These are decision examples used during development. They do not measure
whole-game accuracy, playing strength or perceived realism.

## Bullet selector revision 26

The quiet middlegame vote now traces a piece through up to two intervening
own turns. For example, after a knight moves from c3 to e4 and both sides
make flank pawn moves, the selector can still connect e4 to a protected
outpost on d6. It looks for a legal pawn defender and checks whether an
enemy pawn could challenge the square. A quiet return to c3 gets less
support unless the piece is under attack, adds an attack on an enemy
piece, or adds protection to a threatened friendly piece. Forcing moves
interrupt this short history. With no history the route factor is neutral.

Within v25's material-checked quiet vote, the position policy weight is
multiplied by 1.5 for a knight continuation or 0.5 for a delayed reversal.
These are design choices. The vote ramps up from zero to 75% between
10 and 15 seconds remaining. Each eligible move participates fully up
to a .02 expected score gap, then linearly less until .04. The group
retains its total probability. Other review stages still have their own
thresholds, including the short-clock shortlist.

The focused tests in `src/test_bullet_search.py` use constructed positions
and controlled policy inputs. They verify the direction of these effects,
color symmetry, tactical exceptions, preview isolation and probability
conservation. They do not measure playing strength or perceived realism.

## Bullet selector revision 25

The position model now has a stronger vote when choosing between quiet
middlegame plans. In the previous offline experiment, a broad blend lifted
25...Bxh3 over 25...Qe5+ in game 190160356308 and gave ...Rfe8 more
weight despite Qxc4 in 190159534616. Both positions now have regression
tests. The new blend only moves probability between reviewed, legal moves
within .04 of the best expected score that pass bounded material review.
Checks, captures, promotions, immediate quiet returns and excluded moves
cannot receive that vote. Use the same .75 blend fraction tested previously,
keeping the eligible group's total mass. Repetition and tactical checks
still run afterward. Skip previews, checks against our king, openings,
endings and clocks at or below 10 seconds. Tal Rapid, timing, authentication,
the userscript and the rule-derived endgame tables are unchanged.

### Fresh replay

We froze the change before scoring the next 120 eligible December games
from the v24 archive ordering, excluding both earlier manifests and the
local Caruana archive. The [game list](analysis/bullet-v25-split.txt)
covers 44 Hikaru, 45 WonderfulTime, 28 Jospem and 3 NihalSarin games.
The older network training provenance remains uncertain. This tests
transfer to elite 1+0 play. It cannot establish how playing the bot feels.

| Replay | n | Top match v24 → v25 | Mean recorded probability | Brier | Clipped NLL |
|---|---:|---:|---:|---:|---:|
| All |596|59.90 → 60.23%|48.97 → 49.10%|.55784 → .55806|1.8842 → 1.8837|
| Quiet middle |243|55.97 → 56.79%|41.66 → 41.97%|.60825 → .60819|1.8704 → 1.8691|
| Forcing |197|74.62 → 74.62%|65.29 → 65.29%|.37854 → .37929|1.1702 → 1.1702|

191 distributions changed. With 5,000 paired game bootstrap draws,
the quiet middlegame mean recorded probability gained 0.31 percentage
points (95% interval +0.11 to +0.51). Top-match change was less certain
(−1.20 to +2.87 points). Mean confidence rose overall from 63.87%
to 64.24%. Brier was essentially flat overall and slightly worse on
forcing positions. Neither the tactical loss proxy nor the immediate
reversal rate improved. Both favorites matched in 85 → 87 of 245 adjacent
pairs. These are small improvements in choice, with no established gain
in overall calibration. The same 13 checking mates and 32 defended
conversions passed, with identical conversion lengths.

In 190164421008, 22.f3 at 44.9 s covers e4 and g4 against
the knight on g5. Its weight rose from
57% to 63%. In 190164424140 the model missed the idea of transferring
the knight via e4 to d6. Both moves lost probability, from 25% to 22%
and from 18% to 14%. Long-term coordination remains a weakness.

### Complete games and timing

[Sixteen paired games](analysis/bullet-v25.pgn) scored +8 −7 =1 against
5d2709f. That is 53.1%, with a wide 95% bootstrap interval of 34.4–71.9%
over eight opening/seed pairs. Same 1+0 method as v24 with seeds 251 and
419. The first pair was identical. No demonstrated strength advantage.

* Game 3 at 48.13 s, after 19.f5 Bg8, the weight of g4 rose from
  48.1% to 49.5%. White continued with Rg1, h4 and g5, then used
  the king to stop Black's a-pawn before promoting the c-pawn.
* Game 13 at 49.03 s, 18.Nec3 still had 9.4%. After ...Qf7 the knight
  immediately returned to e4. White gave Black time to push ...f3 and
  ...g5 and later took queenside pawns while the king was exposed.
  Black mated on move 45. This revision does not solve all indecision.

On the repeated 30-position local CPU probe median / p95 / max ms went
from 228/281/312 to 224/316/328 at 30 s, 96/134/153 to 93/139/162
at 5 s and 13/29/36 to 13/25/27 at 0.5 s. Longer clocks can incur
extra material checks. Both produced 22 legal prepared lines.

Use the same archive layout as v24 with V24 pointing to the baseline players directory.

```sh
SPLIT=analysis/bullet-v25-split.txt
python audit_bullet_v24.py "$V24" "$ELITE" "$SPLIT" 12 full > /tmp/old.jsonl
python audit_bullet_v24.py . "$ELITE" "$SPLIT" 12 full > /tmp/new.jsonl
python report_bullet_v24.py /tmp/old.jsonl /tmp/new.jsonl
python audit_bullet_quiet.py "$ELITE" /tmp/old.jsonl /tmp/new.jsonl
python match_bullet_v24.py "$V24" 25 > /tmp/paired.pgn
```

## Bullet selector revision 24

Baseline [8139774](https://github.com/p4stuckonrepeat/maia-bot/commit/81397742ff8247bb0d5b771e83c5d967287d5818).
**Mixed overall.** Quiet middlegame predictions improved on fresh games.
The match was encouraging but inconclusive. The usual problems with excessive
confidence and missed long-range counterplay remain. No human playtest,
GM rating, or realism claim. No network retraining, clock model change,
Stockfish, accuracy targets, or scheduled mistakes.

### Evidence and decisions

Read the [decision review](analysis/bullet-v24-review.md) alongside the
[v23 games](analysis/bullet-v23.pgn), [16 clocked games](analysis/bullet-v24.pgn)
and [two local practice sessions](analysis/bullet-v24-practice.pgn). The
review includes positions, recent moves, clocks, candidates, model votes,
bounded tactics, sampled moves and possible continuations.

* **Quiet choices.** In October the recorded move was excluded 23 times
  in 296 decisions. In 19 of those it never reached value review. The
  position policy alone scored .5175 Brier, the initial blend .5332,
  the exchange-adjusted distribution .5378 and the final one .5453
  (intermediate metrics substitute final on bypasses). On 124 quiet
  middlegame decisions, Brier rose from .5892 after exchange review to
  .5994 after context weighting. The later blend and quiet temperature
  together left it at .5975 before the remaining guards. We dropped the
  overlapping context boost and temperature in ordinary middlegames,
  keeping the bounded preference blend, repetition and tactical filters.
  When the top position vote is below 60%, one omitted position choice
  with at least 1.5% support can reach ordinary batched review outside
  check. The initial prototype also widened short-clock choices. It
  displaced Rgg6 at 6.6 s in November game 190201097931, so we kept the
  existing budget through 10 s and in previews.
* **History.** Hiraku 5.8.0 sends up to 600 contiguous observed plies
  for Caruana Bullet only. The server replays legal moves, rejects
  post-terminal play and compares the complete normalized FEN including
  counters. Missing frames restart the trail. The board-only fallback
  and seven-ply clients still work. Other presets retain the seven-ply
  cap. The practice board already has its own game. No new session state
  or cross-game cache. The encoder still uses eight snapshots. Repetition
  uses the supplied history. Plans and forecasts can look back six own
  turns for an interrupted fianchetto, a newly supported central lever
  or doubling rooks. Vacated supports expire. Check, legality, attacks,
  tactical balance and value separation can veto a plan. The preview
  checks observed moves against the forecast as well as position and game.
* **Imminent promotion.** In v23 game four, 28...Rxc5 had 60% final
  probability even with a material warning of −5. The value head gave
  every option nearly zero and the tactical policy backed the capture.
  ...Rf8 also fails to Nd7+. Near an enemy pawn on the seventh, compare
  the bounded capture and promotion review with up to three additional
  noncapturing checks per candidate. An incomplete check list cannot
  certify the alternative. Drop a loss of at least a minor piece only
  with a comparable reviewed alternative losing at most a pawn.
  ...Ka7 and ...Bc6 survive here. No saving line is established.
  The earlier 21...Qc3+ still avoids the discovered check after ...Qxd4.
  This guard operates during value review, with no general solution to
  long races, quiet king interception or fortress defense.
* **Conversion.** Allow safe capture of the opponent's last pawn when
  our own pawns or pieces remain. Check for stalemate and recaptures.
  V23 game one now gets 100% Qxh6 at move 68 instead of 47%. The
  existing KQK, KRK and KPK rule tables are unchanged.

### Separation, calibration and uncertainty

Public Chess.com monthly archives, standard clocked 60+0, both ratings
at least 2800, at least 32 plies. [Frozen game IDs and sides](analysis/bullet-v24-split.txt)
cover Hikaru, Jospem, NihalSarin and WonderfulTime. We excluded all
2,234 distinct IDs in the local historical Caruana archive and deduplicated
across players. No ID overlap across splits or with that archive. The
Leela-derived network's training provenance and complete prior evaluation
history are unknown. Openings and players recur. This is elite transfer
evidence, with no fresh Caruana-specific sample or weaker-opponent cohort.

October 2026 was development (60 games, 296 turns). November was selection
(60 games, 299 turns). The resulting build was frozen before December
(100 games, 499 turns). No December tuning. Per game, sample an opening,
three adjacent turns and the penultimate turn of the named player.
Skip sole moves and expired clocks. Use the preceding own clock or 60 s.
Forcing means in check or the **recorded** move captures or gives check.
Opening is the first 16 plies, ending is then at most 12 pieces. This
differs from v23's prediction-dependent labels. Multiclass Brier and
natural-log NLL use all legal moves, with the recorded probability floored
at 1e-6 for NLL. Unclipped NLL is infinite for both. Expected sampled
agreement means mean mass on the recorded move.

| December | n | Brier v23 → v24 | NLL | Top % | Sampled % |
|---|---:|---:|---:|---:|---:|
| All |499|.5581 → .5558|1.942 → 1.855|57.5 → 58.5|50.09 → 50.02|
| Quiet middle |210|.6697 → .6573|2.279 → 2.012|49.0 → 51.0|39.6 → 39.9|
| Quiet all |337|.6708 → .6652|2.420 → 2.286|49.3 → 50.4|40.6 → 40.8|
| Forcing |162|.3237 → .3284|.948 → .960|74.7 → 75.3|69.9 → 69.3|
| Opening |100|.6057 → .6060|2.001 → 2.001|51 → 51|46.3 → 46.3|
| Middle |329|.5166 → .5110|1.682 → 1.518|60.8 → 62.3|52.2 → 52.1|
| Ending |70|.6850 → .6946|3.080 → 3.234|51.4 → 51.4|45.5 → 45.5|
| White |225|.5375 → .5325|1.941 → 1.842|59.6 → 61.3|50.9 → 50.9|
| Black |274|.5750 → .5750|1.943 → 1.866|56.2 → 56.9|49.4 → 49.3|
| ≤10 s |51|.6795 → .6775|3.286 → 3.284|51 → 51|45.9 → 46.1|
| >10–30 s |92|.4654 → .4698|1.639 → 1.521|66.3 → 66.3|57.3 → 57.1|
| >30 s |356|.5647 → .5606|1.828 → 1.738|56.2 → 58.4|48.8 → 48.8|

Paired bootstrap, 5,000 resamples of games, 95% intervals for v24 minus v23.
Overall Brier [−.00685, +.00263], NLL [−.225, +.027], top match
[0, +2.01] percentage points, sampled [−.26, +.12] points.
Quiet middle across 87 games had Brier [−.0199, −.0052] and NLL
[−.574, −.044]. Forcing Brier worsened [+.00013, +.01011].
These are exploratory subgroups, with no multiple-comparison adjustment.
The position policy alone scored .5325 Brier, 1.185 NLL, 60.5% top and
46.3% sampled. It predicts recorded moves better on several measures,
but bypasses the tactical and conversion checks. The unreviewed blend
scored .5477, 1.217, 57.7% and 46.4%.

| Favorite range | v23 n · mean confidence / hit % | v24 n · mean confidence / hit % |
|---|---:|---:|
| <40% |85 · 34.3 / 30.6|91 · 33.8 / 34.1|
| 40–<60% |146 · 49.6 / 39.7|139 · 49.5 / 42.4|
| 60–<80% |92 · 68.1 / 62.0|93 · 67.9 / 60.2|
| ≥80% |176 · 93.8 / 83.0|176 · 93.8 / 83.0|

Exclusions fell from 39 to 35, with five recovered quiet middlegame
choices. The new exclusion was 63...Rb4 in 189142137794 where ...Kxf5
safely takes the last enemy pawn. Recorded nonfavorites as a proxy for
credible alternatives averaged 16.44% mass (212) → 16.19% (207).
Across 205 adjacent pairs, both favorites matched 35.6% → 37.6%,
while the mean product of recorded probabilities fell 25.44% → 25.20%.
These are teacher-forced proxies. Strategic continuity remains uncertain.

### Ablations and practical tests

November Brier/NLL went from .55855/2.006 to .55642/1.946. With the new
selector and seven plies only, three distributions changed and NLL was
1.978. Removing plans changed 14 distributions, NLL 1.977. Most of the
difference came from one recovered ...d5 in game 186630314880.
Removing the passer guard changed one distribution, NLL 1.947.
Removing the conversion extension changed none. The new endgame logic
needs targeted tests. Brier rounded to .5564 without plans or with seven
plies. The evidence for broad planning gains is weak.

* The 16-game budget used four fixed openings, seeds 241 and 397, both
  colors, 60 s after the forced line and no increment. Each move costs
  the greater of process CPU or modeled think time. V24 scored +8 −5 =3,
  59.4% with 95% paired bootstrap [40.6%, 78.1%] over eight seed/opening
  pairs. Shared openings, correlated play and machine speed limit inference.
  Game 1 coordinated Ra3 and promotion. Game 6 got behind the passer
  with ...Ra6. Game 11 wasted time after Rd7 and game 16 gave up the
  exchange. Game 8 took until move 84 to promote despite multiple passers.
* Two additional assistant-played practice games charged one second per
  White move. In the first, after my early queen loss Black simplified
  with ...Qxf6 and caught the c- and a-pawns before 44...Ra4#. In the
  second I left material hanging and Black finished 21...Qg3+ 22.Kh1
  Qg1#. These are functional playthroughs against weak opposition.
* Both builds solved the same 13 historical checking mates in two at
  30 s and 2 s. Both had one favorite with a bounded loss of three or
  more on the December sample. Both mated 60/60 in KQK and 60/60 in KRK
  (median 11 and 13 plies), plus 80/80 in two other bare-king starts.
  Against a scripted promotion-seeking defender in four starts × eight
  seeds at a fixed 5 s, both mated 32/32. Mean own moves fell 10.47 →
  9.97. Only the two queen starts improved. The v23 game one position
  fell from median 8.5 to 7.5. This defender is not optimal.
* Profiling the local probe put 13.2 of 19.4 s in ONNX calls including
  previews, 1.58 s cumulative in mate checks and 1.21 s in material
  checks. The extra slot uses the existing value batch. No global
  inference cache. In the final reverse-order 30-position probe, median /
  p95 / max process ms at 30 s were 250/333/438 → 248/334/357, at 5 s
  111/166/174 → 115/157/193, at 0.5 s 15/55/76 → 17/28/31.
  A previous pass had 30 s p95 349 → 406 ms. Expect run-to-run variance
  and some extra work in ambiguous positions. Both produced 22 legal
  previews. Deployment smoke measures server and runner timings separately.

### Reproduce

From players/, set V23 to the players/ directory of a detached baseline
worktree. Set ELITE to a folder containing Chess.com public API game
arrays saved as lowercase username plus month, for example hikaru12.json
from /pub/player/hikaru/games/2026/12. Save the games array from each
response. Use the frozen manifest because monthly archives can grow.
CARUANA is the historical folder produced by fetch_bullet.py.

```sh
sha256sum --quiet -c SHA256SUMS
SPLIT=analysis/bullet-v24-split.txt
python audit_bullet_v24.py "$V23" "$ELITE" "$SPLIT" 12 full > /tmp/old.jsonl
python audit_bullet_v24.py . "$ELITE" "$SPLIT" 12 full > /tmp/new.jsonl
python report_bullet_v24.py /tmp/old.jsonl /tmp/new.jsonl
python audit_bullet_v24.py trace "$V23" analysis/bullet-v23.pgn full > /tmp/trace.jsonl
python match_bullet_v24.py "$V23" > /tmp/paired.pgn
python audit_bullet_defended.py "$V23"
python audit_bullet_defended.py .
python audit_bullet_forcing.py "$CARUANA" .
python audit_bullet_endings.py
python audit_bullet_finishes.py
python audit_bullet_latency.py
PYTHONPATH=src python -m unittest test_bullet_search test_calibration test_audit_bullet_openings
```

For ablations use month 11 with short, no-plan, no-passer or no-conversion.
The trace command replays all decisions with at least two legal moves.
The older PGN only has starting budgets, so those clocks are estimates.

## Bullet selector revision 23

Baseline [8658928](https://github.com/p4stuckonrepeat/maia-bot/commit/86589286521e3fab422af0ad1edf37d7dc1f8194).
The two Bullet networks, position network, pace model, Tal preset, authorization
and client contract are unchanged. This revision changes Caruana Bullet only.
It makes no rating or human-indistinguishability claim.

### What changed

* The old review could recover a move rejected by the tactical network and
  then normalize it against other poor choices. In one Najdorf practice
  loss after ...Be5, Qg5 had 99% tactical support but only 13% final mass.
  Qh6 allowed ...Bxg3. The expected scores of all five choices were below
  0.08. The new review protects a credible escape from an attack on a
  heavy piece in that situation. At 30 seconds the replay gives Qg5 94%.
* The bounded material search didn't generate noncapturing checks outside
  evasions. A second game exposed ...Qxd4 Re4+ followed by Rxd4.
  The rook opens the h3-c8 diagonal while attacking the queen. Initially
  discounting ...Qxd4 left it playable and it recurred. The new check
  examines every evasion before dropping this move, requires a viable
  alternative backed by the tactical network and leaves uncertain cases
  to a softer correction. This is still bounded material analysis.
* Check for forcing mates in two before the ordinary shortlist. Verify all
  defenses for a checking first move with at most three replies. At one
  second or less and in previews, check only supported moves with a single
  defense. Skip model inference entirely for a sole legal check evasion.
  Speculative arrows decline quiet heavy material losses. Each actual
  practice turn is recomputed from the legal position. No server-side queue
  of moves is executed on trust.
* Reconstruct up to three own turns of preparation, including interrupted
  fianchettos on either wing, newly supported central pawn levers and rook
  doubling. Recheck occupancy, legality, attacks and tactical support.
  Keep one such candidate available for review. Reduce repeated winning
  positions among close choices. Existing pawn targets and passer support
  still come from the board. No per-user plan is stored on the shared Bot.
  The seven-ply interface bounds how far this can look back.
* On training games the plan detector found 6,688 opportunities. Caruana
  chose a detected continuation 1,432 times versus 1,361 expected by the
  position policy. A grid fit gave a log-odds correction of 0.2 (6.25 nats
  lower total loss versus zero). The previous immediate Black bishop
  multiplier was 1.5. No second bonus stacks on that move. Opening counts
  already tracked the major first replies well. After 1.e4 the training
  archive has 149 ...e6, 68 ...g6 and 41 ...c5 out of 373. Keep these
  position-keyed counts across move orders.
* A power of 0.85 minimized Brier score among tested temperatures on
  1,100 training-bucket decisions. Broad softening and the first tactical
  changes reduced mean favorite confidence from 66.40% to 65.13% on
  995 validation decisions, but Brier worsened from 0.53392 to 0.53745.
  Limit softening to close quiet middlegame choices, protecting tactical
  exclusions. There is no scheduled error, rating target or added noise.
* A 165 kB local retrograde file covers both colors in standard KQK, KRK
  and KPK without castling rights. It encodes wins and draws, with distance
  to mate or winning promotion for defender-to-move entries. The solver
  works from chess rules. Its values ignore move counters and repetition
  claims. With spare pawns against a bare king the stripped position is
  only a guide after actual-board safety checks. Other pawn races, minor
  pieces and defended rook or queen endings still use the existing bounded
  policies. In the first development game, from
  `6Q1/8/7K/8/8/4k2P/8/8 w - - 0 65`, White took 14 more moves.
  Four replay seeds after the change needed 7, 5, 5 and 7.

### Measurements

Source was the Chess.com public API for fabianocaruana, 2,234 standard
60+0 games. The training scan saw 78,578 player turns with clocks including
forced turns, 9,294 same-square captures and 7,443 other captures. Splitting
by game ID follows the original training convention. Bucket 2 supplied
temperature and tactical examples. Buckets 2–9 supplied the plan fit.
Bucket 1 was used for development. Bucket 0 is separate for this release,
but older revisions used it in development. Openings can recur across
splits. There is no untouched prospective strength test.

| Offline test | v22 | v23 |
| --- | ---: | ---: |
| KQK, wins out of 60 and median plies to mate | 60, 13 | 60, 11 |
| KRK, wins out of 60 and median plies to mate | 59, 21 | 60, 13 |
| KQK, 32 mixed-color alternate defenses, median plies | 13 | 9 |
| KRK, 32 mixed-color alternate defenses, median plies | 18 | 11 |
| Rook with extra material, two starts, wins in 80 | 80 | 80 |
| Two rooks, 12 trials, mean own moves | 7.25 | 7.25 |
| Queen and rook, 12 trials, mean own moves | 7.58 | 7.58 |
| Queen and spare pawn, 12 trials, mates by move 25 | 11 | 12 |
| Same start, mean own moves, failures scored as 26 | 12.58 | 6.33 |
| Checking mates in two, top hit at 30 s and 2 s | 10/13 each | 13/13 each |
| Conditional lines legal after the predicted trigger | 22/22 | 22/22 |

The extra 32 starts per piece used seed 222, mirrored odd starts and
a defender taking captures then alternating by pair between distance
from the king and random escapes. All 64 converted for both revisions.
The other ending trials use the existing center-seeking defender.
These are small, correlated technique checks. On 13 selected mates even
13/13 has a Wilson 95% lower bound around 77%. The mate test selects
actual wins ending in checkmate with a checking solution, at most three
responses and at least six pieces. It measures a specific pattern, not
general tactical strength. Preview legality does not establish optimality
or predict how often an opponent follows the trigger.

A 30-position Sicilian probe measured median process CPU of 282 → 306 ms
at 30 seconds, 120 → 127 ms at 5 seconds and 14 → 14 ms at 0.5 seconds.
The respective 95th percentiles were 376 → 415, 151 → 158 and 22 → 24 ms.
These runs shared a two-CPU quota with other tests. The extra verification
has a cost. With no competing tests the medians were 215 → 244, 89 → 101
and 9.9 → 10.3 ms. The added CPU buys explicit checking-line coverage,
including the three missed finishes. These timings exclude Fly and network
latency.

### Archive replay and game review

| Category | Decisions | Top match v22 → v23 | Brier v22 → v23 | Clipped NLL v22 → v23 |
| --- | ---: | ---: | ---: | ---: |
| All | 1,085 | 58.62% → 58.71% | .57094 → .56959 | 2.664 → 2.674 |
| Opening | 223 | 61.43% → 61.43% | .52421 → .52387 | 1.602 → 1.601 |
| Quiet | 415 | 52.05% → 52.05% | .65416 → .65527 | 3.108 → 3.115 |
| Forcing | 316 | 71.20% → 71.52% | .43172 → .42539 | 1.827 → 1.813 |
| Ending | 131 | 44.27% → 44.27% | .72264 → .72383 | 5.081 → 5.178 |
| At most 10 s | 100 | 44% → 44% | .77000 → .76610 | 5.332 → 5.450 |
| Above 10 s | 985 | 60.10% → 60.20% | .55073 → .54964 | 2.393 → 2.392 |

222 games, 2,000 paired game bootstrap draws. The 95% interval for the
overall Brier difference is [-.00358, .00066] and for clipped log loss
[-.00522, .03594]. The final queen correction was checked by rerunning
all 106 games (522 decisions) where a sampled turn could reach the
changed fork logic and retaining identical-path results elsewhere.
The ordinary NLL is infinite for both builds because they exclude some
played moves. The table floors the recorded probability at 1e-9. The one
additional exclusion (95 → 96) was 85...Qa4 at 0.2 s in 188413344872.
Bullet now prefers 85...Ke4 for a faster KQK conversion. The quiet NLL
increase is small but consistent (95% interval +.00135 to +.01240).
We kept the quiet adjustment because it reduced the gap between mean
favorite probability and hit rate from 5.18 to 3.54 points. It does cost
exact sampled agreement there (40.18% → 39.42%). Overall expected
agreement was 49.38% → 49.37%. Confidence remains excessive, especially
above 90% (279 v23 decisions, mean confidence 97.7%, observed 84.2%).

Both builds had 4 material-loss flags and 8 quiet returns. Of 22
opportunities to repeat, both favored a repeat 11 times. They also
favored the inferred plan 24 times in 100 opportunities (23 recorded).
Mean probability on these plans went from 21.61% to 21.94%.
There is no clear broad improvement in strategic continuity here.

[Six paired games](analysis/bullet-v23.pgn) scored two wins, two draws
and two losses against v22. Only three starting positions were used, one
per seed, with reversed colors. In game two Black forced a repetition
with ...Ng3+ and ...Nf1+. In game four the new verification found
21...Qc3+ and 22...Kb8, avoiding the discovered check twice, but failed
to contain the f7 pawn and lost. Game five reached a stalemate after
the defender held a lone pawn. The development build also lost four,
drew one and won one on time against the unchanged internal Tal player
using the same short clocks, outside Tal's usual rapid setting. There
is no evidence for a rating increase from these games.

### Reproduction

Use Python 3.12, python-chess 1.11.2 (package chess) and ONNX Runtime
1.22.1. From players/ run the following, with V22 set to the absolute
path of the players/ directory in a separate baseline checkout. Monthly
archives must be lists of standard 1+0 games from fetch_bullet.py.
The public data changes over time. Do not mix monthly file formats.

```sh
python build_bullet_endings.py
sha256sum -c SHA256SUMS
python fit_bullet_plans.py "$ARCHIVE"
python audit_bullet_forcing.py "$ARCHIVE" "$V22"
python audit_bullet_forcing.py "$ARCHIVE" .
python audit_bullet_endings.py
python audit_bullet_finishes.py
python audit_bullet_latency.py
python duel_bullet.py "$V22" caruana
cp audit_bullet_v23.py audit_bullet_latency.py "$V22/"
python "$V22/audit_bullet_v23.py" "$ARCHIVE" 0 > /tmp/v22.jsonl
python audit_bullet_v23.py "$ARCHIVE" 0 > /tmp/v23.jsonl
python compare_bullet.py /tmp/v22.jsonl /tmp/v23.jsonl
PYTHONPATH=src python -m unittest test_bullet_search test_calibration test_audit_bullet_openings
```

The duel starts from a board snapshot. Charge the greater of modeled
thinking time and process CPU to avoid benchmarking scheduler delays
from parallel experiments. No network delay is modeled. Clock drift can
change continuations. Replays use full game history and the previous
recorded player clock. Sample one opening turn, up to three consecutive
later decisions and the penultimate player turn, deduplicating overlaps and
excluding forced moves. The forcing category uses check status or a v22
favorite that captures or checks. Endings have at most 12 pieces after
the opening. The loss proxy is a bounded material swing of at least three
on the favorite, which can include legitimate sacrifices. Same-piece
continuation and quiet returns are descriptive proxies for intent.

## Bullet selector revision 21

From ply 16 with over ten seconds left, the final selector blends the
reviewed probabilities with a second vote from the Caruana position and
recent-move policies. Each distribution gets half the weight. The new
vote cannot revive an excluded move. If its preferred continuation has
both a lower position score and less recent-move support than the original
favorite, the selector keeps the original distribution. In the archived
French Defense game 40163405599, this restores 9.O-O-O as the favorite
after 8.Bg5 cxd4 while keeping 9.Nxd4 playable.

A Sicilian practice game exposed 26.Qxh7 Rh6, trapping the queen.
On reviewed turns from ply 16, queen captures of pawns on the far three
ranks now get a separate check for quiet rook attacks. A penalty requires
a comparable safe alternative and a material loss on every reply examined,
including counterchecks. The exchange calculation is bounded and can
miss compensation. Prepared lines, the opening repertoire and Tal are
unchanged.

### Paired replay

Run the v21 audit script with each selector using
`python players/audit_bullet_sequences.py ARCHIVE_DIR --samples 6`.
The URL seeds sampling without replacement. The first draw matches
the earlier one-position audit. The replay reused identical network
outputs, shortlists and review scores from v20 on 222 archived 1+0 games.

| Measure | v20 | v21 |
| --- | ---: | ---: |
| Recorded move probability, 1,322 decisions | 50.34% | 50.75% |
| Top matches | 790 | 793 |
| Brier score, lower is better | 0.54225 | 0.54180 |
| Mean probability of the favorite | 64.58% | 65.55% |
| Recorded move probability, first 222 decisions | 49.58% | 50.09% |
| Top matches, first 222 decisions | 131 | 129 |

The sampler became slightly more concentrated. On draws four through
six (659 positions) top matches stayed at 391 and Brier rose from
0.54366 to 0.54619. These games informed revisions, including the
decision to temper the blend. The small differences are exploratory.
They measure choices at recorded positions and give no Elo estimate.

## Bullet selector revision 20

Version 3 (`bullet/caruana/tactical.onnx`, identical to v19's network)
still proposes moves for tactical screening. Version 4
(`bullet/caruana/net.onnx`) guides the choice between close alternatives
outside familiar openings. Using version 4 for both jobs reduced coverage
in a replay of prepared lines. Keeping the two roles separate preserves
the existing material checks while letting recent play inform the choice.

Version 4 adds 80 inputs to the previous 207. The first 32 identify the
pieces involved in both halves of the last turn, including captures,
checks, castling and promotion. The other 48 link each legal move to
changes in control since the previous turn, lost defenders, pawn cover,
lines opened for other pieces and available movement. For example, a knight
can move out of a rook's way without itself attacking the queen. If there
is no history the two snapshots coincide and the change flags stay off.
Square control is geometric and can include pinned pieces.

For a 1+0 clock above one second and at most ten seconds the two-move
shortlist can keep one extra move by the piece just played. It needs
support from the Bullet model and blended policy, cannot be an unforced
return, and must pass the immediate mate and material checks. It is still
subject to the usual review. Speculative replies keep the v19 policy and
bounded shortlist because the opponent's next move is unknown. The last
second uses the existing fast path. Tal and the extension are unchanged.

In rook or queen versus one pawn, the bot takes a free last pawn if the
capture preserves mating material and avoids stalemate. Against a pawn
more than two steps from promotion it also avoids returning to positions
already seen when a safe alternative remains. This is a local check and
cannot prove a win. In a practice replay starting from
`8/PK6/8/3k1p1p/1R5P/8/r7/8 w - - 4 81`, the prior line repeated.
The revised line approached with the king and ended in Rxh3, Kf1, Rh1#.

Run `python players/audit_bullet_sequences.py ARCHIVE_DIR` with the same
archives on each version. The script samples one non-forced decision per
eligible game from ply 16 onward, using the clock before the decision.
Add `--rush` to sample the short-clock window or `--validation` to use
the validation split. The same-piece measure tracks moves starting at the
previous destination. The Brier score sums squared probability errors over
legal moves and is lower for better predictions. Agreement with a recorded
move alone does not measure playing strength or perceived realism.

### Paired replay results

| Sample and measure | v19 | v20 |
| --- | ---: | ---: |
| 68 short-clock decisions, recorded move excluded | 27 | 24 |
| Same piece again, short clock (recorded 51.47%) | 42.70% | 44.32% |
| Short-clock top matches | 30 | 30 |
| Short-clock Brier score | 0.86699 | 0.81822 |
| 222 decisions across clocks, top matches | 131 | 131 |
| Across clocks, expected sampled match | 49.54% | 49.58% |
| Across clocks, Brier score | 0.56176 | 0.56190 |

These are separate samples with overlapping games. The archive has been
used across iterations, including for the choice to keep the v19 proposal
model. Results are exploratory. Performance across clocks was nearly flat.
The strongest change was the distribution of replies under pressure.

## Bullet selector revision 19

After Black plays ...g6 or ...b6, the reviewed selector favors developing
the bishop to that square when both networks support the plan and the
exchange check finds no material loss. Among 57 held-out opening decisions
after a flank step with that bishop move legal, Caruana followed through
53 times. At 50 seconds with a 90% model clock fraction the expected
frequency went from 88.61% to 89.69%. This small sample informed the
change and is exploratory.

In a Catalan practice game the selector restored 14...axb5 after 14.c6
attacked the queen on b7. The tactical policy found a three-point loss.
When a comparable safe move exists the selector now discounts such
unsupported losses and excludes them from scored previews. Checks and
promotions retain their existing treatment. The selector also discourages
quiet moves allowing a supported enemy pawn to reach the sixth or seventh
rank attacking the queen when a comparable alternative prevents it.

The opening audit now compares v18 and v19. The older measurements below
are historical. These heuristics may still miss delayed compensation,
and the pawn check only considers the immediate reply.

## Bullet selector revision 18

Kenneth Regan's [report to the Association of Chess Professionals](https://www.cse.buffalo.edu/~regan/chess/fidelity/ACPcover-and-report.pdf)
treats known opening moves separately from independent decisions. That
distinction motivated a separate audit of repertoire coverage. The changes
below are based on the player's own training games.

In familiar openings with more than ten seconds left, the shortlist can
include up to three extra moves played at least five times in training.
They pass the same immediate mate check and subsequent selection rules.
This restores occasional lines such as 1.Nc3. The cutoffs are local choices.

Run `python players/audit_bullet_openings.py ARCHIVE_DIR` on the same
archives as training. The audit now preserves all 227 move orders across 195 positions
and uses a fixed 45-second review budget. Inspired by the use of grouped
game insights in [Kaladin](https://github.com/lichess-org/kaladin), it reports
results by color and first move. It uses no classifier or detection scores.
Small subgroups should be interpreted cautiously. On 633 held-out decisions across
195 positions, the number of recorded moves assigned zero probability
fell from 37 to 22. Top matches stayed at 356. Expected sampled agreement
fell from 45.29% to 45.02% while the multiclass Brier score improved from
0.55861 to 0.55633 (lower is better). These exploratory results measure
repertoire coverage and calibration, without establishing playing strength.

## Bullet selector revision 17

Regan and Haworth's [Intrinsic Chess Ratings](https://www.cse.buffalo.edu/~regan/papers/pdf/ReHa11c.pdf)
distinguishes a standout choice from a set of nearly equivalent alternatives.
We apply this idea to the practice player's existing expected point estimates.
The cutoffs below are local design choices. No external evaluation or rating
estimation runs during play.

When multiple reviewed moves fall within 0.04 points of the strongest,
ordinary play retains the v16 probabilities. When one move stands out,
the gap to the second move determines how much to discount alternatives.
A prepared line with a scored review only uses moves in that close group.
If those moves together had less than half the probability, the planner
waits for the actual turn so a shallow review cannot manufacture confidence.
Forced moves and early book lines can still skip the scored review.

## Bullet selector revision 16

The v3 network adds 48 inputs to the previous 159. It sees up to three
moves by each player, including the last capture, which pieces came under
attack, ways to defend them, shared targets and changes in king cover.
The model uses the same training split and hidden layers. The emphasis on
human decisions and board geometry draws on [Maia-2](https://arxiv.org/abs/2409.20553)
and [Chessformer](https://arxiv.org/abs/2605.19091). It uses neither model's
weights.

Outside familiar openings, the final review uses the raw network preference
to redistribute probability among moves within 0.04 expected points of the
best reviewed choice. Rejected moves stay out. This adjustment fades away
in sparse endings. Prepared replies use the same preferences.

On one position per test game from ply 16 onward (222 positions), the full
selector's most likely move matched the recorded choice 129 times in v15
and 133 times in v16. The mean probability of playing the recorded move
rose from 48.53% to 49.04%. These are exploratory comparisons on a reused
sample. They cannot establish a rating or how the opponent feels to play.

In a practice game with a rook and two pawns against a lone king, the bot
repeated a position. It now avoids repetition when a safe alternative exists,
protects minor pieces and encourages safe pawn advances against a lone king.
The last two starts in `audit_bullet_endings.py` replay stages of that game
with colors reversed. Under identical seeds against a center-seeking defender,
the v3 model before the ending fix mated 27/40 and 32/40 times. With the fix
it mated 40/40 times from each start. The random three-piece tests gave 59/60
rook mates and 60/60 queen mates.

## Bullet selector revision 15

A prepared line formerly picked the most common book response or the
highest network weight on every visit. Preparing a move could therefore
erase variation present in ordinary play. The planner now reviews the
same legal candidate set as the regular Bullet selector, using a shallow
review. It can sample either of two well-supported responses. A clear
favorite remains the answer, and diffuse positions can wait for the real
turn. Predictions use a separate random stream. The ordinary selector
gives more weight to taking back a piece when tactically sound and checks
for a material gain before reducing the weight of an optional trade.

In a local replay of 87 positions from 30 games, v14 covered the actual
opponent move 37 times. With a fixed simulation seed v15 covered it 39
times. In both runs 25 of the prepared lines also matched Caruana's
recorded reply. All 133 v15 lines were legal and allowed no mate in one.
This small replay does not establish a strength or game rating change.

The [Maia paper](https://arxiv.org/abs/2006.01855) motivates looking at
individual decisions in context. The tests below measure chess behavior
on a computer practice board. No platform detection scores are used.

## Bullet selector revision 14

In deeper reviews the bot considers up to two additional forcing replies
in the existing second inference batch. An alternative check, promotion
or capture can refute an otherwise appealing move. The fast path stays
in place at 15 seconds or less. The selector discounts unlikely moves
that also trail on value, and distinguishes initiating an exchange from
taking back a piece. The revision 14 paired curve audit compared v13 and v14 on
reviewed decisions with identical shortlists.

Against a lone king, the rook and queen routines now compare escape
areas, bring the king closer, discourage repeated positions and look
for mate in two near the edge. For a reproducible check run
`python players/audit_bullet_endings.py` from the repository root.
The same starts and random seeds produced these results within 100 plies.

| Material | Positions | v13 mates | v14 mates |
| --- | ---: | ---: | ---: |
| King and rook | 60 | 21 | 58 |
| King and queen | 60 | 51 | 60 |

The defending king prefers free captures and the center. Results against
that simple defense do not establish a game rating or guaranteed conversion.

## Bullet selector revision 13

In sparse positions the selector relaxes its preference for small value
advantages when under pressure and unsure of the next move. It retains
revision 12's rejection threshold for large losses. On the same 105 late
positions with recorded clocks the expected share losing at least five
points rose slightly from 12.1% to 12.4% (recorded moves 17.1%).
The earlier paired audit compared revisions 12 and 13. It measures internal
predictions on reviewed moves only and excludes speculative previews.

The optional authenticated /premoves route estimates up to three likely
computer replies from the policy and opening frequencies. It checks each
response for immediate mate threats and skips uncertain branches. Planning
uses a bounded review without the deep second pass and never consumes the
regular move sampler's random draws.

## Bullet selector revision 12

The selector now tightens its evaluation as the board empties, independent
of move number. Under pressure it reduces this adjustment by up to 55%,
so that the learned Caruana policy still influences late decisions.
The mate checks, candidate count and clock budget are unchanged.

Run `python players/audit_bullet_curve.py ARCHIVE_DIR` to compare the latest two revisions on identical shortlists. The late rows are a subset of the
overall results starting at ply 66, the old phase transition. The audit
counts only turns that reach the value comparison, excluding the last
three seconds. Its internal estimates cannot measure Elo or game ratings.

With recorded clocks, the expected share of moves losing at least five
percentage points of predicted result changed as follows.

| Sample | Decisions | Revision 11 | Revision 12 | Recorded moves |
| --- | ---: | ---: | ---: | ---: |
| Overall | 409 | 17.5% | 18.1% | 19.3% |
| Ply 66 onward | 105 | 9.5% | 12.1% | 17.1% |

## Bullet selector revision 11

Revision 10 strongly preferred the highest estimated result even when
Caruana's recorded choices favored a different move. Revision 11 keeps
the same candidates and reply checks. When it compares continuations,
it gives more weight to the bundled Caruana policy and reduces the
influence of small differences in estimated result. The penalty steepens
above a 10.5 percentage point gap. In the middlegame, the cutoff ranges
from 15 points in calm positions to 22 under maximum pressure.

A first trial gave up too much strength in long games. The revision 11
selector gradually tightens its evaluation and gives more weight to
the tactical shortlist as the game progresses. This starts after ply
66 or below 14 pieces, whichever happens first. The adjustment reaches
its full effect at ply 98 or eight pieces. At that point the cutoff is
8.5 points even under pressure.

Calibration used 463 reviewed decisions from the scratch network's
validation split. Opponent ratings are used only for reporting. The revision 11 audit
compared revisions 10 and 11 on identical inputs, using the same loss
definition and sampling protocol described below. Run it with
`--alternate` to sample up to three additional turns from each game after
excluding the initial sample. Both sets use the same test games, and
the larger Caruana network may have seen these games during training.

With estimated clocks, the following share of reviewed decisions lost
at least five percentage points of predicted expected result.

| Opponent | Positions | Caruana | Revision 10 | Revision 11 |
| --- | ---: | ---: | ---: | ---: |
| Below 2700 | 135 | 20.7% | 13.4% | 16.2% |
| 2700–2999 | 138 | 21.0% | 14.4% | 19.2% |
| 3000 and above | 135 | 16.3% | 12.6% | 16.8% |
| All | 408 | 19.4% | 13.5% | 17.4% |

The average estimated loss per reviewed move rose from 1.76 to 2.23
percentage points, compared with 2.98 for Caruana. With recorded clocks,
the rate of losses of at least five points was 13.6% for revision 10,
17.5% for revision 11 and 19.3% for Caruana across 409 positions.

Revision 11 scored one win, four draws and three losses against revision
10 in local 1+0 simulations, swapping colors after e4 e5, d4 Nf6, e4 c5
and c4 e5. This small sample suggests a possible strength cost. The
calibration metric uses the same network that helps choose moves and
cannot establish an independent accuracy score or playing rating.

## Bullet selector revision 10

Caruana can play a very clean game when the opponent leaves clear replies.
Close, unfamiliar decisions allow a wider range of plausible moves. The
extension supplies up to seven previous plies and no opponent rating. Both
interfaces respond to the position the opponent creates. Neither assigns
a target accuracy or game rating.

The selector uses the leading policy probability, disagreement between
the two networks, checks faced on the last four turns, and time remaining.
When the extension omits clocks, the same training medians described below
supply an estimate. A check stays in the recent history for several turns.
No player state is shared between games. The pressure adjustment applies
only when the selector compares continuations. It leaves familiar book starts,
forced replies and the last three seconds on their existing paths.

The prior gets sharper when the player policy has a clear favorite. Under
pressure, the penalty for a plausible alternative falls more gradually.
The maximum allowed difference in predicted expected points rises from
8.5 to 16.5 percentage points. The existing mate checks still apply.

Run `python players/audit_bullet_curve.py ARCHIVE_DIR --workers 4` on
the monthly files from `fetch_bullet.py`. The audit samples up to 50 games
per opponent rating range from the scratch model's test split. It selects
up to three decisions per game from ply 12 with more than three seconds
left and replays the last seven plies. For decisions where the sampler
applies, it compares both revisions on the same candidates and includes
the recorded move in the scoring pool even if absent from the shortlist.
Loss is the drop from the best one-ply expected result in that pool.
The audit averages over the bot's distribution of moves. The evaluator
also participates in selection, so these numbers are internal diagnostics.
The larger network's training overlap with these games is unknown.

The December 2026 archive sample contained 2,234 games. On the extension
path, the following percentages show how often a move lost at least five
percentage points of predicted expected result. The opponent groups use
the Chess.com Bullet rating recorded in the archive.

| Opponent | Reviewed positions | Caruana | Revision 9 | Revision 10 |
| --- | ---: | ---: | ---: | ---: |
| Below 2700 | 135 | 20.7% | 7.9% | 13.4% |
| 2700–2999 | 138 | 21.0% | 6.1% | 14.4% |
| 3000 and above | 135 | 16.3% | 5.7% | 12.6% |
| All | 408 | 19.4% | 6.6% | 13.5% |

With recorded clocks, the corresponding aggregate rates across 409 positions
were 19.3%, 6.4% and 13.6%. Clock-dependent shortlists change which decisions
qualify. Add `--spread` to replay every qualifying decision in up to ten
games per group with estimated clocks and report percentiles of mean loss
across games. Replays always follow the recorded game after each decision.
These comparisons do not measure playing Elo or Chess.com Game Review scores.

## Bullet selector revision 9

This replaces the external review introduced in revision 8. Both networks
run locally with ONNX Runtime. No UCI process or external evaluation service
participates. The scratch model and tactical rules supply the first estimate.
The Caruana policy independently scores all legal moves, including defenses
omitted by the scratch model. Familiar openings use a 55/45 mixture in favor
of the Bullet network. Elsewhere the Caruana policy leads, with the Bullet
model adjusting the odds. Immediate mates take priority. Candidate screening
rejects moves allowing mate in one when a safe alternative exists.

For contested decisions the value head compares up to five continuations.
Above 15 seconds outside familiar openings, it can also check the most likely
reply to each of two leading moves, giving more weight to refutations.
This is selective lookahead and can miss unexpected defenses. Alternatives
within 1.2 percentage points of the top expected result keep their relative
odds. Larger gaps reduce their weight, with a cutoff at 8.5 points.

At ten seconds or less the shortlist shrinks to two. At three seconds the
bot skips position evaluation and adds no artificial wait. In the last second
it uses the scratch policy and tactical rules alone. The practice board plays
familiar lines faster and gives more time to surprising resources.

In a local comparison against revision 7 the new selector won 15 and drew
one of 16 simulated 1+0 games. Each played both colors after each of eight
opening pairs (e4 e5, d4 Nf6, e4 c5, c4 e5, d4 d5, e4 c6, Nf3 d5, e4 e6).
Clocks counted the longer of local computation and sampled thinking time.
These games measure relative performance against one opponent. They do
not establish an Elo rating.

Version 2 has 159 inputs per legal move. To compare threats on both sides
of the board, the network sees the most exposed piece and the number of
pieces under pressure before or after a move. The exposure estimate uses
attacker and defender geometry. It can count pinned attackers or miss a
tactical defense. It never vetoes a move.

The network can identify changes to isolated, doubled and passed pawns.
It also sees progress and missing pawns on each file for both players.
The remaining inputs are hand-designed chess features. They describe piece counts,
source and destination squares, exchanges, attacks, defenders, king proximity,
checks, mate, recent moves and the clock before the decision. Missing clocks
use interpolated median training clock fractions at ten-ply intervals,
pooling plies from 100 onward. Version 2 used four plies of history. Versions 3 and 4 use up to six.
The network has no recurrent state or explicit long-term planner.

The selector takes mate in one and screens for immediate mating replies.
It normally considers up to ten moves with at least 3.5% of the leading
probability. It widens the choices if none avoid immediate mate and a
material loss of two or more points. Revision 5 also considers promotions and captures of pieces outside
the shortlist when they gain at least two points. It examines up to four
further plies of captures, promotions and forced check evasions anywhere
on the board, capped at 64 reply moves per candidate. This is a local
tactical search. The API search_calls field counts external engine calls. Material influences sampling less under time pressure. This short
lookahead can miss forks and underestimate sacrifices with delayed compensation.

One endgame rule adjusts sampling when Caruana has a rook or queen and
faces only a king with at most one pawn. Prefer immediate mate and avoid
immediate stalemate when alternatives exist. Against a bare king, avoid
offering a heavy piece, favor bringing the king closer and restrict escape
squares. If all options are filtered out, retain the original distribution.

The service also loads `bots/caruana/net.onnx` for position review and rapid.
The Bullet API returns `policy_family=bullet-mlp-v3+v4`.
Tal and non-Bullet presets retain their previous behavior. Custom ratings
and session modes remain on their own backend.

## Training

The public Chess.com archives yielded 2,234 standard 60+0 games. We retained
2,230 with usable decisions. Positions with only one legal move are excluded.
The split uses SHA-256 of the numeric game ID modulo ten. Bucket zero is
test, one is validation and all others are training. Openings can recur across
splits. Training uses AdamW with a cosine learning rate schedule for up to 24 epochs.
Validation loss selects the checkpoint.

| Split | Games | Decisions |
| --- | ---: | ---: |
| Training | 1,805 | 78,227 |
| Validation | 203 | 9,011 |
| Test | 222 | 9,572 |

To rebuild from this directory, install python-chess, NumPy, CPU PyTorch
2.8 and ONNX 1.17. Use fresh scratch directories. The public archives change
over time, so future runs may use different games.

```sh
mkdir -p /tmp/bullet-data/features
python fetch_bullet.py /tmp/bullet-data/games
python prepare_bullet.py /tmp/bullet-data/games /tmp/bullet-data/features
python train_bullet.py /tmp/bullet-data/features bullet/caruana/net.onnx
```

This trains version 4. Keep the existing `tactical.onnx` alongside it.
To reproduce version 3 use the v19 training scripts and 207-column inputs.
The service only needs the exported models and ONNX Runtime. Refresh the
model entry in SHA256SUMS after retraining. Keep game archives and cached
feature shards outside the repository.

## Results and limitations

Run `python evaluate_bullet.py /tmp/bullet-data/features bullet/caruana/net.onnx`
with the training dependencies and ONNX Runtime. Add `--validation` for the
validation split and `--contexts` to break out recaptures, defenses and clock pressure. This measures raw network outputs before tactical and endgame adjustments.

| Test metric on 9,572 decisions | First network | Version 2 | Version 3 | Version 4 |
| --- | ---: | ---: | ---: | ---: |
| Top choice match | 37.60% | 40.24% | 41.35% | 42.16% |
| Expected sampled match | 25.68% | 27.54% | 29.06% | 29.95% |
| Mean log loss | 2.04653 | 1.94521 | 1.90091 | 1.87835 |

Over 3,506 positions with a newly attacked movable piece, the raw
network's top match rose from 46.43% to 47.75%. With a recapture
available it fell from 70.11% to 69.55% over 1,054 decisions. These
groups overlap. The full selector also uses a separate tactical review.

On 9,011 validation boards the first network assigned 2.52% of total
probability to quiet moves leaving at least three points of material
exposed. Version 2 assigned 0.72%. Caruana played such moves 0.64% of
the time. Quiet excludes checks, evasions, captures and promotions.
This measure can include deliberate sacrifices. On test boards, quiet
immediate reversals remain less common than recorded, 1.65% in v2, 1.58% in v3 and 1.60% in v4 versus 2.13%.

On a smaller sample of one position per test game from ply 16 onward,
the previous live selector matched 61.3% by top choice and version 2
matched 40.1%. The live network’s training overlap is unknown. The
test split was also used for reporting the first network, so these results
are exploratory. They do not establish GM strength or style fidelity.

In 24 seeded 1+0 self-play simulations the raw network produced four
stalemates. With the ending rule the same seeds produced 21 mates, two
threefold repetitions and one insufficient-material draw. These simulations
used the model clocks for decisions and a 240-ply limit without flagging.

## Bullet selector revision 3

The selector checks whether the opponent can land a knight or pawn fork
without an immediate recapture. It also favors development, castling,
activity near the king and passed pawn advances. It discounts unforced
backtracking, routine equal exchanges and some quiet checks. Strong model
preferences carry more weight with time on the clock.

Against a lone king, the rook and queen ending rule now scores all legal
choices directly to retain king approaches outside the usual shortlist.
It gives extra weight to keeping the defending king near the edge.

## Bullet selector revision 4

For the first 16 plies, 434 recurring positions have move counts from
Caruana’s 1+0 training split. Rebuild them with
`python fit_continuations.py /tmp/bullet-data/games bullet/caruana/continuations.json`.
Positions need four observations. Counts contribute up to 85% of the
starting probabilities before tactical screening. The network handles
unfamiliar positions directly.

In the middlegame the selector favors maintaining cover around the king
and supporting pawn targets when quiet alternatives are similarly likely.
The board uses the sampled decision time with no extra delay in the last
three seconds. Extension responses remain immediate.

## Bullet selector revision 7

The scratch model and tactical rules supply all move proposals. Starting
at ply six, the position output of the bundled Leela-derived Caruana
network estimates the expected result after up to four proposals with at
least 0.2% probability. Its move output is unused. Within 2.5 percentage
points of the best estimate, proposals keep their relative odds. Larger
gaps reduce sampling weight exponentially, more steeply past ten points. At less than 18% clock remaining
only two proposals are evaluated. At 5% or below, with a lone opposing king
or a single qualifying candidate, the selector skips the extra evaluation.
This adds inference time, and the estimates can be wrong.
