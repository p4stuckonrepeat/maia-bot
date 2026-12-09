# Reproduce the offline runs

Use the exact commit containing this directory. Prerequisites: Python 3.12,
CPU PyTorch 2.8, python-chess 1.11.2, NumPy 2.3.5, pinned Maia3 runtime.
The reference run used nine available vCPUs and roughly 10 GiB of RAM,
with one or two inference threads per process. Prefer sequential
reproduction with low memory. All model scoring uses local assets.

```bash
python -m pip install 'torch==2.8.0+cpu' --index-url https://download.pytorch.org/whl/cpu
python -m pip install chess==1.11.2 numpy==2.3.5 requests pyyaml \
  git+https://github.com/CSSLab/maia3@1e13597c42d4858b7cfd7cfdae01e297263364b2
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
```

Set `$CHECKPOINT` to the verified [tal-v2-model release's](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/tal-v2-model)
`tal-v2-79m.pt`, not an upstream unadapted Maia checkpoint or any
ChessDS weight. Set `$ARCHIVE` to [PGN Mentor Tal.zip](https://www.pgnmentor.com/players/Tal.zip),
`$EXTERNAL` to the pinned [Classic Chess score export](https://classicchess.com/api/v1/public/games/export/?archive_player=mikhail-tal),
`$SF` to the [Stockfish 17.1 official Linux x86-64 AVX2 binary](https://github.com/official-stockfish/Stockfish/releases/tag/sf_17.1),
and `$OUT` to a new run directory. Verify the SHA-256 values in
[`evidence/manifest.json`](evidence/manifest.json); asset name alone is not a pin.
No upstream Maia weights are needed for the offline loader (the exact
Tal checkpoint has all state tensors). The parity test's original
runtime can require an initialized official Maia model cache, depending
on upstream installation. The public dataset/weight files are not repeated
in this branch.

`$PHASE5` is the directory of the pinned, pre-existing nonreserve
`screen.pgn` and `dev.pgn`. If needed, reconstruct them with the
[Phase5 score builder at the fixed v7 research commit](https://github.com/p4stuckonrepeat/maia-bot/blob/62abb7f3155bd6e635150475a5c91469c3cb3f4c/research/v7_attack_corpus.py)
in a separate prep location and only supply the two permitted PGNs to
this evaluator. That builder also materializes the reserved partition;
do not copy, open, or supply that output here. Run data prep:

```bash
mkdir -p "$OUT"
V6=research.v6_independent
python -m "$V6.split_guard" --archive "$ARCHIVE" --screen "$PHASE5/screen.pgn" --out "$OUT/split"
python -m "$V6.split_guard" --archive "$ARCHIVE" --screen "$PHASE5/dev.pgn" --role dev --out "$OUT/dev"
python -m "$V6.external_guard" --archive "$ARCHIVE" --external "$EXTERNAL" --out "$OUT/external"
for cut in split dev external; do
  role=historical-test
  [ "$cut" != external ] || role=historical-external
  python -m "$V6.historical" --pgn "$OUT/$cut/$role.pgn" --role "$role" --checkpoint "$CHECKPOINT" \
    --book book-tal.json --out "$OUT/history-$cut" --n-games 30 --turns-per-phase 5 --threads 2
  python -m "$V6.continuation" --pgn "$OUT/$cut/$role.pgn" --manifest "$OUT/$cut/$role-manifest.json" \
    --predictions "$OUT/history-$cut/historical-rows.jsonl" --out "$OUT/continuation-$cut.json"
done
python -m "$V6.consistency" --games "$OUT/split/historical-test.pgn" \
  --manifest "$OUT/split/historical-test-manifest.json" --checkpoint "$CHECKPOINT" \
  --out "$OUT/consistency.json" --threads 2
```

Use the tactical harness with the authenticated split and external cohort
separately. The actual policy moves are computed and recorded before the
engine is opened, and the evaluator can instead take the immutable
`tactical_policy_picks.jsonl` with `--picks`. Never use the engine's
verdict to pick the move being evaluated.

```bash
for cut in split external; do
  role=historical-test
  [ "$cut" != external ] || role=historical-external
  python -m "$V6.tactical" --pgn "$OUT/$cut/$role.pgn" \
    --manifest "$OUT/$cut/$role-manifest.json" --checkpoint "$CHECKPOINT" \
    --stockfish "$SF" --out "$OUT/tactics-$cut" --score-model --threads 2
done
```

Arena and calibration (all boards stay local):

```bash
python -m "$V6.anchor_calibration" --stockfish "$SF" --out "$OUT/calibration"
CFG=$(python -c 'import json,sys; print(json.dumps(dict(checkpoint_path=sys.argv[1],threads=2,mode="practice",strength="master",style=True,book=True)))' "$CHECKPOINT")
CHECKPOINT_SHA=6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62
args=(--factory "$V6.model:load" --factory-config "$CFG" --checkpoint-sha256 "$CHECKPOINT_SHA" \
      --stockfish "$SF" --cap 200 --policy-seed 6083)
paired=(--opening sicilian_najdorf --opening ruy_lopez_closed --opening french_advance --opening queens_gambit_declined)
python -m "$V6.arena" run "${args[@]}" --label Tal-v6-master-practice --nodes 600 --output "$OUT/n600"
python -m "$V6.arena" run "${args[@]}" --label Tal-v6-master-practice --nodes 150 "${paired[@]}" --output "$OUT/n150"
python -m "$V6.arena" compare --reference "$OUT/n150" --challenger "$OUT/n600" \
    --compare-node-budgets --output "$OUT/budget-paired.json"
python -m "$V6.arena" verify --input "$OUT/n600"
```

Run the identical-settings decoding ablations and second sampling seed:
 
```bash
python -m "$V6.arena" run "${args[@]}" --decode-greedy --label Tal-v6-master-practice-greedy \
  --nodes 150 "${paired[@]}" --output "$OUT/n150-greedy"
python -m "$V6.arena" run "${args[@]}" --decode-greedy --label Tal-v6-master-practice-greedy \
  --nodes 600 --output "$OUT/n600-greedy"
# As in the original sample, but changing only the seed (do not duplicate the seed flag):
python -m "$V6.arena" run --factory "$V6.model:load" --factory-config "$CFG" \
  --checkpoint-sha256 "$CHECKPOINT_SHA" --stockfish "$SF" --cap 200 --policy-seed 19191 \
  --label Tal-v6-master-practice-resample --nodes 150 "${paired[@]}" --output "$OUT/n150-resample"
for nodes in 150 600; do
  python -m "$V6.arena_summary" --input "$OUT/n$nodes" --compare "$OUT/n$nodes-greedy" \
    --out "$OUT/paired-decoding-$nodes.json"
  python -m "$V6.arena_decision_audit" --arena "$OUT/n$nodes" --checkpoint "$CHECKPOINT" \
    --stockfish "$SF" --out "$OUT/decision-audit-$nodes.json"
done
```

Only replay-verified runs contribute to headline metrics. The fixed-choice
audit verifies seeded reproduction on completed trajectories before
running an external local referee on the frozen sampled and greedy
choices. Unfinished arena games are not assigned a draw.

```bash
export TAL_V6_CHECKPOINT="$CHECKPOINT" TAL_TACTICAL_STOCKFISH="$SF"
export TAL_TACTICAL_AUTH_PGN="$OUT/split/historical-test.pgn"
python -m unittest -v "$V6.test_evaluation_guards" "$V6.historical_test" "$V6.arena_test" \
  "$V6.test_tactical" "$V6.test_model_integration"
```

Without the actual inputs, the branch test workflow runs only lightweight
contracts. It does not deploy or claim actual inference. The historical
and arena runners additionally verify alignment, legal moves and game
terminations. Check tool versions and CPU differences if exact scores
shift at near ties.
