# Caruana Bullet

The standard Bullet practice preset starts with probabilities over all legal moves
from `bullet/caruana/net.onnx`. A shared neural network scores each move
using two hidden layers of 96 and 48 units with ReLU activations. The
training objective is to predict Caruana’s actual move. Training uses no teacher scores or pretrained weights. Play uses a soft opening prior and no external engine. The selector combines the Bullet model with the bundled Leela-derived
Caruana network. The existing pace model controls timing.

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
pooling plies from 100 onward. Version 2 used four plies of history. Version 3 uses up to six.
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

The service loads both networks so it can also serve rapid. Both have the
relative name `caruana/net.onnx` within their respective directories.
The API returns `policy_family=bullet-mlp-v3` for the scratch network.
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

The service only needs the exported model and ONNX Runtime. Refresh the
model entry in SHA256SUMS after retraining. Keep game archives and cached
feature shards outside the repository.

## Results and limitations

Run `python evaluate_bullet.py /tmp/bullet-data/features bullet/caruana/net.onnx`
with the training dependencies and ONNX Runtime. Add `--validation` for the
validation split and `--contexts` to break out recaptures, defenses and clock pressure. This measures raw network outputs before tactical and endgame adjustments.

| Test metric on 9,572 decisions | First network | Version 2 | Version 3 |
| --- | ---: | ---: | ---: |
| Top choice match | 37.60% | 40.24% | 41.35% |
| Expected sampled match | 25.68% | 27.54% | 29.06% |
| Mean log loss | 2.04653 | 1.94521 | 1.90091 |

On 9,011 validation boards the first network assigned 2.52% of total
probability to quiet moves leaving at least three points of material
exposed. Version 2 assigned 0.72%. Caruana played such moves 0.64% of
the time. Quiet excludes checks, evasions, captures and promotions.
This measure can include deliberate sacrifices. On test boards, quiet
immediate reversals remain less common than recorded, 1.65% in v2 and 1.58% in v3 versus 2.13%.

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
