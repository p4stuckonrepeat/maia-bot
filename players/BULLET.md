# Caruana Bullet

The Bullet practice preset uses two small networks trained from scratch
to predict Caruana's moves. Both score legal moves with two hidden layers
of 96 and 48 units and ReLU activations. Neither uses teacher scores or
pretrained weights. During play the selector also uses a soft opening prior
and the existing Leela-derived Caruana network. No external engine runs.
The existing pace model controls timing.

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
