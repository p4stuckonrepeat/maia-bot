# Clocked demo calibration

Run on a separate machine with Python 3.11+ and Stockfish 17.1. The HTTP client checks for a demo posture. No chess site is contacted. Only use a server you control. Keep credentials in the environment. From the repository root run

```sh
python3 -m pip install -r calibration/requirements.txt
export DEMO_URL=https://YOUR-APP.fly.dev
export STOCKFISH=/usr/games/stockfish
# Set MOVE_KEY privately in your runner's environment.
./calibration/run.sh --output report.json
```

Open report.json on your phone. The file is replaced after every completed pair. Keep the adjacent report.state for restart. Rerun the same command after interruptions. Failures abort the unfinished pair, never score an HTTP error as a loss. Use a new output name when changing the build or settings. Use --label to identify your deployed revision. For a smaller trial use --pairs 1 --output trial.json (eight games). One runner per output. Allow multiple days for the full sequential run. Keep the runner awake.

## Protocol

- Each of four arms gets 100 openings with two colors, 50 games against each requested tier. The same 100 lines and tier assignments are shared. Five families × five pairs per tier. The order of pipelines alternates. The first ten plies are fixed and uncharged. Lines are derived from [lichess-org/chess-openings, CC0](https://github.com/lichess-org/chess-openings/tree/48a8c0e733facfdc9a3723fe882e51ec28014074). This is a fixed opening sample, not the online opening distribution.
- Tal uses 600+0, Hiraku 60+0. Wall time includes HTTP transit, server delays and engine calls. No artificial clock credit. A local UCI opponent receives both clocks and chooses its own time. Natural server cache and pondering are left on according to server settings. Network asymmetry matters. A flag against insufficient mating material draws. Claimable draws are taken immediately. Each HTTP request sends the current FEN only.
- Stockfish plays through UCI bestmove with strength limiting. Read settings.requested_to_actual before interpreting ratings. Stockfish 17.1 caps the 3200 tier at 3190. The independent analysis process runs after play at unrestricted strength, default depth 14, with a second root-restricted search for the played move when needed. Loss bins are fractions. A loss above 100 cp is a tactical-error proxy and can include positional mistakes. Mate scores use ±100000 adjusted by distance.
- uci_scale_estimate solves the logistic expected-score equation over actual tier settings. ci95 resamples whole opening pairs within tier 5,000 times at full sample size. Null means missing data or an unbounded/unsupported estimate. Exact 0% or 100% has no finite estimate. Intervals exclude opponent miscalibration. A platform rating, including a Chess.com 3200 claim, requires a separately validated rating bridge. No automatic version or posture changes.
- by.family and by.tier show scores and clock outcomes. time_forfeit_rate counts actual flag losses. flag_rate also includes drawn flags. p95_request_ms includes pacing. Check complete before treating an arm comparison as final.

## Optional human evidence

Pass --reference references.json --sample 500 with files relative to the manifest. Example

```json
{
  "tal": {"historical":"tal-heldout.pgn","player":"Tal, Mikhail","target":"rapid.pgn"},
  "hiraku": {"historical":"hikaru-heldout.pgn","player":"Hikaru","target":"bullet.pgn"}
}
```

Either profile or reference type can be omitted. Without references human metrics are null. Supply independently held-out standard games, with no training overlap and known human provenance. Match the player header exactly ignoring case. Target files must come from the intended rating pool. The runner filters WhiteElo/BlackElo within ±50 and TimeControl exactly 600+0 or 60+0. It samples up to 500 post-opening decisions per profile per source with a fixed seed. Historical agreement compares the player's recorded move to one fresh sampled /move per position per arm. Target distribution uses the same judge and bins as the bot. Total variation ranges from zero to one. Different positions, phases and selection biases limit comparisons. Empty supplied datasets fail explicitly.

Run tests with `cd calibration && python3 -m unittest -v test_tournament`. Set STOCKFISH to include the loopback test with an artificial HTTP opponent, accelerated clocks, real UCI engine and restart verification.

## Human tier references

The CC0 [January 2025 rated standard archive](https://database.lichess.org/standard/lichess_db_standard_rated_2025-01.pgn.zst)
provided the first 192 MiB (bytes 0 through 201326591). We took the first
100 complete, parseable games per tier in archive order with both ratings
within 50 inclusive, at least 40 plies, clocks, normal termination, no
custom start and neither player titled BOT. This screens declared bots
only. Of ten rating matches at 3200, all ten included a BOT. No extrapolation.

This is a convenience sample near midnight UTC on January 1. Repeat players
and mixed speeds matter. For example, 76 of the 2400 games were 60+0,
versus 54 at 2200. Do not interpret the differences as isolated rating
effects. Each human-games.json record contains the source URL, ratings,
time control, [UCI, seconds before move] pairs and matching losses.
A missing previous clock is unknown. First moves use base time.

Stockfish 15.1 (Debian 15.1-4 amd64, default NNUE, one thread) searches
each successive position at 5000 nodes with a fresh hash per game.
Following the DSC convention, scores are clipped to ±1000 cp, including
mates. Loss is max(0, score before minus score after) for the mover.
This shallow proxy includes search noise. ACPL and sample variance use
game means across both colors. Blunders count losses >=150 per whole game.
Accuracy pools plies with loss <=30, including forced moves. Opening covers
plies 1–10. Later positions with <=12 pieces are endgames. Under30 overlaps
the phases. For comparison, metrics.bands assumes five percentage points
for accuracy and returns no verdict for incomplete cohorts.

To recompute from the cache, use the calibration requirements and run
the following at the repository root. To resample instead, pipe decompressed
monthly PGN into python -m calibration.human > games.json and substitute
games.json for the input cache. A partial compressed prefix causes zstd
to report premature EOF. Discard its incomplete last game.

```sh
python -m calibration.human calibration/human-games.json "$STOCKFISH" > scores.jsonl
python -m calibration.metrics calibration/human-games.json scores.jsonl
python -m unittest calibration.test_human
```

## Offline candidate experiment

With profiles/requirements.txt installed, MODEL_DIR pointing at the packed
checkpoints and STOCKFISH pointing at Stockfish 15.1, run from the root:

```sh
python -m calibration.selfplay /path/to/experiment --count 1
python -m calibration.selfplay /path/to/experiment --count 200
```

The second command resumes the first. Keep each folder tied to the same
source, binaries and machine. A timed search is not bit-reproducible.
Each game file contains pre-move clocks, UCI moves, selection times in ms,
losses and settings. Tier reports include latency and band checks. Only
tiers with 100 human games are eligible. Use a new folder with settings.json
copied and edited to test another set of parameters.

This is an experimental selector, not deployed behavior. It uses both
existing Maia policies, full-root server search budgets and tuned-v1 style
weights. Each trace is replayed twice, reversing Tal/Hiraku colors,
and holds the last known clock per side after trace exhaustion. The games
start on the initial board without session effects or repertoire overrides.
Games end at claimable draws or normal terminal positions. No opening
plies are forced. Warm timings exclude the separate post-game judge and HTTP.

Arrays are opening, middlegame, endgame. The starting K values use 45%,
100% and 115% of the human middlegame 95th percentile loss. Temperature
seeds scale with the middlegame share above 30 cp. The existing clock
factor scales K and its fourth root scales temperature. The explicit
second-choice probability is a quarter of that error share, restricted
to eligible candidates. Ordinary sampling can also select the runner-up.
These are hypotheses for evaluation, not measured optimum values.
