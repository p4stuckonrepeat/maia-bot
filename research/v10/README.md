# Tal v10 experimental candidate

Built from `tal-v7.2-practice-preview` at `dcc6a78`, retaining the pinned
ChessDS DSC-150M v1 weights and historical Tal opening repertoire. Original
v7.2 source files and model weights are unchanged.

## Findings and implementation

The supplied extension sent only the current FEN, so neural history and
repetition context were absent. Its DOM fallback unconditionally assigned
`KQkq - 0 1`, including in positions where those fields were false. Its pawn
attack test ignored the diagonal offset, and an older asynchronous JSON
response could overwrite a newer board's suggestion. Failed requests were
never retried until the board changed.

The v10 extension preserves an initial authoritative FEN and legal observed
transitions. It submits initial FEN, UCI moves, expected current FEN, and mode.
The API replays and validates the history, rejecting mismatches before model
inference. Navigation restores known position snapshots. Unknown midgame DOM
positions without complete metadata wait for a full FEN rather than inventing
castling rights. Tracking begins where the extension first obtains a full FEN;
earlier unobserved moves are not recovered. The backend and client cache using
mode and causal history. Late responses are discarded; board changes clear
arrows immediately, and transient errors retry with backoff.

The modes change computation budgets, not claimed human ratings:

| Mode | Neural board cap | Maximum continuation | Soft budget |
|---|---:|---|---:|
| Bullet | 1 | Native root policy plus immediate mate check | 0.35 s |
| Blitz | 49 | Up to 4 ply | 2.5 s |
| Rapid | 93 | Up to 6 ply | 7 s |
| Classical | 93 | Up to 6 ply | 15 s |

Budgets are checked between batches. One running neural batch cannot be
interrupted, so these are **not hard response deadlines**. On a budget stop,
the last fully completed horizon is retained. The API reports actual depth,
evaluated boards, elapsed time, trigger reasons and cache status. Classical
and Rapid may choose identical moves; Classical permits more time. The root
policy is the fallback if no continuation horizon completes. Claimable draws
do not automatically suppress external-position recommendations.

## Development evidence

`tal/v10_style.json` contains the complete residual experiment, data source
checksum and selection outcome. `history-results.json` contains paired history
ablation results and a small actual-model search diagnostic.

On 300 post-opening development positions from 54 games, the identical native
model matched Tal's recorded move 196 times (65.33%) with causal history and
159 times (53.00%) with FEN alone. NLL was 1.11933 versus 1.60508. The paired
game-bootstrap interval for the exact-match difference was +7.14 to +17.48
percentage points. This isolates **native input history**, not the total
effect of v10 search versus v7.2 search or standalone playing strength.

A 42-feature phase-conditioned residual was fitted on 1,200 original training
positions. Features describe checks, captures, quiet pressure, defensive
relief, material offers, development, centralization, rook activity, king
shield and continuation of preceding moves. No future moves, engine scores
or game results enter the inference features. Adjustment is capped at 0.35
logit units. Strengths 0.25, 0.5 and 1.0 were evaluated on the same development
validation sample, excluding shared first-24-ply opening prefixes and exact
training positions. None improved the predeclared NLL/accuracy criteria.
**The residual is disabled.** Its failed result is retained for reproducibility.

The original game-hash train/validation/test assignment is reused; completed
games of all results are eligible. Original test decisions were not evaluated.
This validation set has been used in prior development, so it is not an
untouched independent test. Upstream neural pretraining overlap is unknown.
Book moves are not included in the post-opening root-policy comparison.

These results do not establish human Elo, exact imitation, or any result about
Chess.com's detection system. There is no detector access or detector test.

## Run and reproduce

For the API, use `Dockerfile.v10` or set `TAL_CHECKPOINT`, `TAL_API_KEY` (at
least 16 characters), and explicit `TAL_CORS_ORIGINS`, then run:

```bash
uvicorn tal.v10_api:build --factory --host 0.0.0.0 --port 8080
```

`GET /analyze?fen=...&mode=rapid` and the existing practice/review paths remain
available. Preferred history-preserving analysis uses authenticated JSON:

```json
{"fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","moves":["e2e4","c7c5"],"expected_fen":"rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2","mode":"rapid"}
```

The public extension template has an empty `API_KEY`; private delivery retains
the user's supplied key. It checks `/health` for supported modes. Against an
older API it uses the FEN route and disables the selector rather than silently
pretending modes are supported.

After installing the pinned container dependencies and SciPy, reproduce the
development experiments with:

```bash
python -m research.v10.fit_style --archive /path/Tal.zip --checkpoint /path/dsc/dsc-150m-v1.safetensors --cache /path/v10-cache --out tal/v10_style.json
python -m research.v10.check_history --cache /path/v10-cache --checkpoint /path/dsc/dsc-150m-v1.safetensors --out research/v10/history-results.json
python -m unittest tests.test_v10_api tests.test_v10_policy tests.test_v72_practice_api research.v6_independent.test_adaptive_research_v72 -v
node --test extensions/test-tal-v10.cjs
```

The fit script reads completed games from the PGN Mentor Tal archive, records
the archive SHA-256, applies the existing deterministic game split, and chooses
at most six positions per game by fixed spacing. No sampled model output is
used to choose the positions. Cached probabilities/features stay outside Git.

## Next research priorities

1. Establish a new event/opening-family-disjoint qualification set before
   tuning more style parameters; include losses and unsound sacrifices.
2. Train history-conditioned continuation objectives on whole Tal games and
   validate three-/five-decision consistency, not only individual move matches.
3. Use independently adjudicated examples of quiet preparation, defensive
   resources, and sustained compensation, with hard negatives and uncertainty
   retained. An unconditional sacrifice or aggression bonus is unsupported.
4. Compare matched standalone games and multi-horizon native continuation
   calibration. A longer search alone need not make a policy more Tal-like.
