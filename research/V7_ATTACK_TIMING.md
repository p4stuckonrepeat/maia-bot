# Tal v7: how an attack begins, survives replies, and ends

The [previous preference phase](benchmarks/tal-v7-preference/report.md)
is negative evidence against weak residual correction, indiscriminate
aggression and coaching with extremely sparse contrast labels.
**Unmodified ChessDS 150M remains the reference.** No production code,
checkpoint, route, or deployment is changed here.

## What ChessDS can express

The [pinned 150M model card](https://huggingface.co/ChessDS/DSC-150M/raw/v1/README.md)
describes 16 1,024-wide transformer blocks with 32 attention heads,
150,907,206 parameters, current board plus seven previous boards, a
legal move head and an auxiliary win/draw/loss head. The
[Chessformer paper](https://arxiv.org/abs/2605.19091) describes the
geometry-aware backbone; ChessDS's implementation is its own human-move
model. The [pinned inference code](https://github.com/ChessDS/chessds-dsc/blob/229ef4291c38c088a9fd3a410e4c0e926a20cea1/chessds_dsc/model.py#L214-L285)
conditions square tokens on both ratings and rating system, venue, time
control and history availability; native encoding carries repetition.
The [input schema](https://github.com/ChessDS/chessds-dsc/blob/229ef4291c38c088a9fd3a410e4c0e926a20cea1/chessds_dsc/predictor.py#L56-L80)
has no player name, era tag, or persistent plan state. Giving it Tal-like
Elo is not Tal identity.

The author reports about 1.62B sampled pretraining positions from recent
high-rated Lichess and TWIC OTB scores, then 71.49M positions in two passes
over 437,051 classical OTB games with both players at least 2400. This
is a disclosed recipe, not a fully reproducible upstream manifest.
[TWIC commenced in 1994](https://theweekinchess.com/chessnews/general/25-years-of-the-week-in-chess),
after [Tal's 1992 death](https://museum.fide.com/champions/mikhail-tal).
That makes direct ordinary-source inclusion of his original games less
likely, not impossible: reprints and replayed openings/positions
could overlap, and ChessDS's own exclusions don't certify our splits.

## Score data and metrics

- PGN Mentor score only, legal completed main lines; no annotation text.
  Remove exact and truncated scores, check metadata encounter aliases,
  quarantine 464 earlier benchmark games and matched showcase picks, then
  separate normalized event/site/year blocks. No new split is
  guaranteed upstream- or alias-free. The locked reserve is not read by
  label extraction, model fitting, or scoring.
- Use only factual game identifiers from the original
  [Chessentials showcase](https://chessentials.com/mikhail-tal-best-games/).
  Restrict the comparison to nine unique PGN Mentor joins and exclude
  the one ambiguous match. Compare with the ordinary corpus and a
  fixed year, length, color, and result matched set. Do not copy
  annotations, train on the highlights, or imply they are a random
  sample of famous chess.
- Track attacking piece identities through legal moves, captures,
  promotions, castling and en passant. Define a launch by a rise in
  defended king-ring pressure, at least two participating non-king
  pieces and an added attacker. A sustained launch stays above the
  pre-move pressure through three actual opposing replies; a coherent
  one retains at least one of the same physical participants across
  all three. Prior quiet buildup is tracked separately. Forced
  turns, incomplete future horizons and the opening/endgame are
  excluded from the primary structural denominator. Fast finishing
  attacks can be censored; publish that count. This does not claim
  the opponent was forced, that a sacrifice was sound, or that Tal
  had a known private plan.
- Cross-player comparison uses a different, established replay proxy
  for quiet preparation and sustained pressure, compatible with the
  prior coach audit. Standardize over positional bins on common
  support, exclude direct focal-player pairings, then test opening,
  mobility, common opponents and recorded-rating sensitivity.
- Standalone temperature comparison uses the exact verified 150M,
  paired openings and colors, full legal support and pre-keyed
  identical uniform random draws for the two temperature arms;
  retain completed-game/cap accounting and opening-cluster
  uncertainty. Historical calibration is reported separately.
  Lower NLL is not the same as a more authentic attack.

## Alternative architecture

Pilot a causal temporal encoder forecasting three defined future
decision horizons using dense completed game trajectories for Tal
and the actual opponent. Compare same-shape snapshot, shuffled
history and role controls. It predicts process, not a policy, and
has no rollout claim. The longer-term experiment would fuse a
dense trajectory state and explicit player conditioning into
intermediate square-token layers, train on large balanced
multi-player scores with dense legal next-move imitation, and
test wrong- and shuffled-identity controls before any rollout.
[Maia4All](https://openreview.net/forum?id=iw4kjcw319) and the
[ALLIE trajectory model](https://arxiv.org/abs/2410.03893) are relevant
precedents, not evidence that Tal can be recovered from a handful of
highlights. Dense proxy labels also don't replace authorized expert
commentary or genuinely out-of-corpus validation.

## Reproduction

Use the CPU dependencies and official assets in [V7.md](V7.md).
```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m research.v7_attack_corpus --archive Tal.zip --output data
python -m research.v7_attack_audit history --data data --output history.json
python -m research.v7_attack_audit rollout --help
python -m research.v7_attack_historical --help
python -m research.v7_attack_forecast --help
python -m research.v7_attack_comparables --help
python -m research.v7_attack_decoding --help
```

[Measured attack-timing and decoding results](benchmarks/tal-v7-attack-timing/report.md).
