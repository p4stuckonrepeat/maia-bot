# Tal v5 — Strategic Imitation

Research only, branched from the standalone DSC-150M v4. No production service,
existing model, or live integration is changed.

## Research protocol

1. Reproduce the v4 metrics with exact game identities, counts, model digest,
   move-selection policy and evaluation conditions. The reported 61.5% and
   sequence counts are historical claims, not results from this branch.
2. Obtain authorized completed Tal PGNs; deduplicate exact and truncated games,
   audit near-duplicates and transpositions, and assign entire games to train,
   development and a separately held reserve. Record dates, source provenance,
   ratings when known, and SHA-256 fingerprints. Foundation pretraining overlap
   is unknown; "unseen" means absent from verified supplied adaptation corpora.
   Do not reuse the prior locked reserve unless provenance confirms it is still
   untouched. Also use post-foundation games by other players for generalization.
3. Run the unchanged DSC-150M benchmark. Evaluate prediction and win/draw/loss
   calibration separately from fixed-node Stockfish move-quality estimates.
   Report openings, middlegames, endgames, cluster uncertainty and counts.
4. Run the strategic residual pilot: 8/16/32/64 historical plies, with and
   without a sequence objective, and frozen baseline. The current causal
   features summarize material, king pressure, mobility, pawn structure,
   move exposure and defense; these are proxies, not verified chess concepts.
5. Freeze a selected candidate and record its hash before releasing a held-out
   reserve. Compare with baseline using paired game-cluster bootstrap; report
   unsuccessful experiments. A positive accuracy interval alone is insufficient
   for release.

## Pending experiments (not implemented or validated yet)

- Internal transformer LoRA/fine-tuning with small parameter budgets and
  regularization, compared to the residual pilot. Verify architecture shapes
  and data provenance; include an unmodified fallback.
- Learned causal token memory of both players' moves; compare attention or GRU
  with pooled features and a no-memory ablation.
- Hard negatives: match actual sacrifices against plausible non-sacrifices and
  rejected attacks against actual quiet preparation. Label using licensed
  annotations, multi-ply material recovery, king safety, and independent
  multi-depth engine review. Audit false positives, false negatives, defensive
  retreats, positional play and endgames independently.
- Player and era embeddings, transfer from related grandmasters with
  player-disjoint controls, annotation objectives, alternate backbones.
  Compare to identical compute-budget controls. No unlicensed annotations.
- Autonomous full games as both colors against fixed opponents and fixed
  seeds; check legality, completion, repetition, tactical/defensive quality,
  and motif distributions against historical games. Teacher-forced sequence
  accuracy is not autonomous performance.
- Value head adaptation: outcome NLL/Brier and calibration by phase, strength
  and date; compare with engine WDL on separate data. The pilot adapts policy,
  not the existing value head.
- Candidate-specific engine quality and WDL comparison, independent motif
  review, inference latency and standalone integration only after validation.
  Avoid promoting a weaker model merely to increase attack frequency.

## Offline entrypoints

Run from the repository root with its pinned dependencies, verified DSC-150M
assets and a local Stockfish binary if desired. All inputs are local completed
PGNs. No service is launched.

```sh
python -m research.unseen_benchmark --assets ./tal_assets \
  --evaluation-pgn external_completed.pgn --reference-pgn train.pgn \
  --reference-pgn dev.pgn --stockfish /path/to/stockfish --output baseline.json
python -m research.strategic_pilot --assets ./tal_assets --train-pgn train.pgn \
  --dev-pgn dev.pgn --player Tal --output pilot
# Freeze candidate and reserve digests independently before final audit.
python -m research.reserve_audit --assets ./tal_assets --train-pgn train.pgn \
  --dev-pgn dev.pgn --reserve-pgn reserve.pgn --checkpoint pilot/SELECTED.pt \
  --checkpoint-sha256 FROZEN_DIGEST --reserve-sha256 FROZEN_RESERVE_DIGEST \
  --output final.json
```

Pilot targets: improve on reproducible 61.5% accuracy, 729 three-move and 246
five-move matches, 7.3% false-positive attacks, while preserving defensive and
endgame performance. Aspirational 65–68% accuracy is not a release guarantee.

Status: initial implementation; model inference, training and reserve results
are not yet measured. No new model has been deployed.


## Advanced experimental modules

- `research.autonomous_games`: baseline and residual candidates play both colors
  versus controlled styles and optional fixed-node Stockfish. Saves PGNs and
  trajectories; unfinished capped games remain unfinished. Controlled styles
  are heuristic opponents, not validated player replicas.
- `research.plan_multitask`: recurrent causal move memory, observed opponent
  profiles, 5/10/15-full-move trajectory labels and residual policy/WDL heads.
  Compare policy-only, no-opponent, no-plan and joint training. Forecasting
  realized trajectories does not prove internal strategic intent. Candidate
  selection is development-only; advanced checkpoints do not yet plug into
  standalone simulation.
- `research.novelty_audit`: finished-game archive-relative novelty with
  transposition-aware position keys and compensation proxies, checked at two
  Stockfish budgets. Requires completed games, not capped PGNs.
- `research.test_advanced` and branch-scoped CI: synthetic causality, model
  initialization and deterministic simulation checks.

```sh
python -m research.plan_multitask --assets ./tal_assets --train-pgn train.pgn \
  --dev-pgn dev.pgn --output plans
python -m research.autonomous_games --assets ./tal_assets \
  --checkpoint pilot/SELECTED.pt --output simulated
python -m unittest research.test_unseen_benchmark research.test_advanced -v
```

Pending: real dataset training; independent held-out candidate evaluation;
integration of the multitask checkpoints into autonomous experiments; learned
plan revision, opponent adaptation and creativity validation; self-play
optimization, player/era transfer and internal backbone fine-tuning. No
historical accuracy, game quality or training improvement is established yet.
