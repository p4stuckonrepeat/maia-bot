# Observed Tal material offers: development expansion

This is an offline dataset diagnostic, not model training or a playing policy. No annotation or model prediction is used. Machine adjudication is not Tal's explanation of a move.

The guarded development corpus is used with its exact PGN hash, membership sidecar hash and pinned v6 book. Noncompleted/nonstandard games, duplicated games and board states, blocked exact-board plies, registered legal book positions, and uniquely forced moves cannot become anchors. Blocked plies contribute no material readout, even as a possible observed horizon for another anchor. Only decisions from ply 24 onward are considered. A candidate is retained when the actual game score shows a fresh material decrease of at least two pawns relative to the decision board at both plies 2 and 4. Observed six-ply support is prioritized, with one deterministic hash order inside each cohort and a cap of three cases per game. The capped allocation aims for one-half losses, three-eighths wins, and one-eighth draws; unused allocations are redistributed by fixed hash. This deliberate stress sample cannot estimate population prevalence.

For adjudication, the actual decision and a legal, hash-selected control are frozen first. The unchanged Stockfish adjudicator also searches both unrestricted roots and tests those roots in both budgets. It uses 12,000/60,000 nodes, depth caps 10/14, one thread and 16 MiB hash per worker; no more than two workers. Strict positives retain machine-score viability and a stable material deficit through six plies. Strict negatives require the existing refutation threshold and material risk through four plies. A loss does not label the player's move unsound. Bound disagreement and insufficient coverage stay uncertain. No thresholds are lowered to hit target counts.

The command writes two atomic fixture shards and their seal before engine scoring. Each worker appends progress locally; use the same command with --score-only to resume an interrupted run against the same seal. The score shards hold judge output separately from label-free fixtures. The report publishes aggregate counts and hashes; do not put full source scores or qualification rows in version control.

```sh
python -m research.v6_tactical_dataset.expansion.sacrifices \
  --pgn development.pgn --pgn-sha256 FROZEN_DEVELOPMENT_SHA \
  --manifest manifest.json --membership development-membership.json \
  --book book-tal.json --stockfish /path/to/stockfish-17.1 \
  --out /temporary/output
```
