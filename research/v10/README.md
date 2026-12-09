# Tal v10 experimental candidate

Built from `tal-v7.2-practice-preview` at `dcc6a78`, retaining the pinned
ChessDS DSC-150M v1 weights and historical Tal opening repertoire. Original
v7.2 source files and model weights are unchanged.

## Behavior audit: API 10.0.2 / extension 10.1.1

[Full benchmark, outcomes and limitations](behavior-v1/REPORT.md).
The recorded-move sample covers 120 decisions from 20 Tal games, including
losses, and six standalone games are replayed in PGN. Rapid matches 77/120
Tal moves versus 76/120 for native: an inconclusive one-move difference.
The correction coefficient and frozen neural weights are retained.

The confirmed defect was the unseeded local opening choice, which repeated
c4 at every fresh start. Game-context seeds now provide stable within-game
choices and variety across games, sampling the actual positive Tal counts
instead of the old flattened/filtered weights. Unseeded review is deterministic.
The client sends the optional `repertoire_seed` through `POST /analyze`, and
client/server book choices are checked with the same seed. No arbitrary bad
moves or response delays are introduced. A stable game ID preserves the seed
across reloads; an unidentified reused board falls back to page/board context.

## Extension interface 10.1.0

The compact matte notch contains the mode, move and a dedicated guide toggle.
The custom picker offers Bullet, Blitz, Rapid and Classical with separate
selected states, keyboard navigation, Escape/outside dismissal and saved
preferences. Move-source details and Close move into the picker footer.
Subtle is the default board guide: a thin sage stroke and small open arrowhead,
with a restrained dark under-stroke for legibility on light squares. Standard
and Off are explicit alternatives. Guide changes do not request new analysis.
The source has no gradients, glow effects, external fonts or UI dependencies.

This is an extension-only interface update; API version 10.0.1 and the local
book/forced-move paths remain unchanged. The real-browser fixture checks
320/390/768/1440 px layouts, mode selection and persistence, guide controls,
keyboard operation, reinstallation and cleanup. It makes no server requests.
Run with the built public script and Playwright installed:

```bash
TAL10_SCRIPT=/tmp/tal-v10.user.js CHROMIUM_PATH=/path/to/chrome node extensions/test-v10-ui.cjs
```

## 10.0.1 latency update

Install the **built standalone userscript**, not the source template. It
embeds 20,616 pinned historical book positions (about 1.62 MB including code).
Book lookup, sole-legal-move replies, and mate-in-one detection work locally
without even a health request or API key. The server independently supports
forced/mate replies without neural inference, bypassing its inference queue.
Browser board mutations schedule a coalesced check after 16 ms; the existing
600 ms interval remains a fallback. Unknown FEN metadata and ambiguous draw
states defer to the API. Local legal sets, tactical claims and client/server
book choices are differentially checked against python-chess on 1,224 valid
positions including castling, promotion, en passant and pinned-pawn cases.

In 10.0.1, client and server shared deterministic historical sampling: positive legal
counts, cutoff `max(2, 0.12 * largest_count)` when supported alternatives exist,
and weights `count ** 0.75`. An FNV-1a hash of initial FEN, causal move history
and position key supplies the weighted draw. Standalone server sessions may
add their session seed. This retains the historical weights, with stable
matching book choices between the client and API for identical analysis input.

For other clear choices, there is a selector-equivalent neural early exit.
The actual search correction and gate share `C = 2.5`. If the leading policy
mass `p0 > exp(C) * p1`, deeper search cannot change the argmax. Among adjusted
candidates the largest possible relative change is `exp(C)`; outside-pool
moves keep their mass, while the winner retains at least `p0 / exp(C)`.
Candidate scores are explicitly validated in `[0,1]`. This proves equivalence
to this bounded selector, not that the chosen chess move is objectively best.
A naive confidence threshold such as 90% is not sufficient and is not used.

The condition holds for 66/300 cached native development roots. In six fixed
eligible non-forced cases, all choices matched a run with the shortcut disabled;
native computation fell from 1.9–9.6 s to 0.18–0.27 s. Full cases are in
`fast-path-results.json`. This is a targeted development latency diagnostic,
not an independent strength benchmark. Difficult positions retain normal
mode budgets and still need a server round trip.

`local-latency.json` records 100 local calls per shortcut in the Node harness:
95th-percentile computation was below 1 ms for book, forced and mate examples.
These are desktop CPU measurements and exclude installation/parse time,
board observation, drawing, and phone/browser scheduling. The offline tests
also assert zero HTTP calls. No claim is made that every move is instantaneous.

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

The public extension template has an empty `API_KEY` and a book placeholder;
the builder embeds the pinned book, and private delivery retains the supplied
key. Only positions needing the API check `/health` for supported modes. Against an
older API it uses the FEN route and disables the selector rather than silently
pretending modes are supported.

After installing the pinned container dependencies and SciPy, reproduce the
development experiments with:

```bash
python -m research.v10.fit_style --archive /path/Tal.zip --checkpoint /path/dsc/dsc-150m-v1.safetensors --cache /path/v10-cache --out tal/v10_style.json
python -m research.v10.check_history --cache /path/v10-cache --checkpoint /path/dsc/dsc-150m-v1.safetensors --out research/v10/history-results.json
python -m research.v10.check_fast_paths --cache /path/v10-cache --checkpoint /path/dsc/dsc-150m-v1.safetensors --out research/v10/fast-path-results.json
python -m unittest tests.test_v10_api tests.test_v10_policy tests.test_v72_practice_api research.v6_independent.test_adaptive_research_v72 -v
python extensions/build_v10.py --output /tmp/tal-v10.user.js
python extensions/audit_v10_moves.py --output /tmp/tal10-move-audit.json
TAL10_SCRIPT=/tmp/tal-v10.user.js TAL10_AUDIT=/tmp/tal10-move-audit.json node --test extensions/test-tal-v10.cjs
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
