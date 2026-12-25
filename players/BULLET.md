# Caruana Bullet

The standard Bullet practice preset starts with probabilities over all legal moves
from `bullet/caruana/net.onnx`. A shared neural network scores each move
using two hidden layers of 96 and 48 units with ReLU activations. The
training objective is to predict Caruana’s actual move. Training uses no teacher scores or pretrained weights. Play uses a soft opening prior. Revision 8 on Fly adds Stockfish review
after the learned policy and uses the player's pace model for board timing.

## Bullet selector revision 8

The Fly service sets `CARUANA_STOCKFISH=/usr/games/stockfish` and reuses
one UCI process under the Caruana lock. The search covers all legal moves,
including moves the learned shortlist missed. With over ten seconds left,
it requests five lines in familiar openings (75 ms) or three elsewhere
(up to 270 ms, depending on uncertainty and clock). It requests two lines
at ten seconds or less (40 ms) and one in the last three seconds (12 ms).
These are engine budgets. Actual elapsed time also includes inference,
scheduling and network overhead.

Only lines within 32 centipawns of the best score participate. A forced
mate takes priority by distance. Each eligible line receives weight
`(0.025 + prior)^0.58 * exp(-gap_cp / 13)`. Practice boards play familiar
lines quickly and spend longer on surprising resources. The extension adds
no artificial wait. Forced legal replies bypass search. If the engine is
absent or fails, the revision 7 neural review remains available. Standalone
Bot callers can enable search with the `bullet_engine` constructor argument.
These changes have no calibrated Elo rating.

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
pooling plies from 100 onward. Only the last four plies enter directly.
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
The API returns `policy_family=bullet-mlp-v2` for the scratch network.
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
validation split. This measures raw network outputs before tactical and endgame adjustments.

| Test metric on 9,572 decisions | First network | Version 2 |
| --- | ---: | ---: |
| Top choice match | 37.60% | 40.24% |
| Expected sampled match | 25.68% | 27.54% |
| Mean log loss | 2.04653 | 1.94521 |

On 9,011 validation boards the first network assigned 2.52% of total
probability to quiet moves leaving at least three points of material
exposed. Version 2 assigned 0.72%. Caruana played such moves 0.64% of
the time. Quiet excludes checks, evasions, captures and promotions.
This measure can include deliberate sacrifices. On test boards, quiet
immediate reversals remain less common than recorded, 1.65% versus 2.13%.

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
