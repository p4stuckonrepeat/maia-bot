# Reproduce the final Tal v7 cycle

Read the [fixed selection protocol](../../V7_FINAL_PROTOCOL.md) first. Do
not mount the reserve in the evaluation workspace. There was no selected
v7 model to evaluate on it.

## Runtime and source files

- Python 3.11 or later; install CPU Torch 2.8 and this commit's
  [pinned dependencies](../../../requirements.txt). The evaluated run
  used FP32 on an approximately nine-vCPU machine with about 10 GiB
  available, no GPU, and two or three threads per inference subprocess.
  Parallel runs share that CPU and memory budget. Numbers are reproduced
  by protocol, not promised bit-identical across CPU implementations.
- `python assets.py "$ASSETS" --fetch` gets and checks native 150M.
  `python smoke.py --assets "$ASSETS"` runs locally. Put the verified
  official DSC-79M v1 model/config in the same asset directory for the
  full reference comparison. See [the manifest](reference-manifest.json)
  for SHA-256 values and upstream locations.
- Extract `policy_distill.pt` from the exact v6 depth-8/rank-8 Actions
  artifact, not a similarly named live or imitation-only model. Check
  the artifact and checkpoint against [the evidence audit](../../V7_FINAL_PRIOR_EVIDENCE.md).
  The previous v7 model is [the committed history-pair policy](../tal-v7-counterfactual/prior-v7.json).
- Optional alternate: install upstream Maia3 using the pinned Git
  revision in the manifest (have pip preserve the VCS installation
  metadata), e.g. `pip install git+https://github.com/CSSLab/maia3@1e13597c42d4858b7cfd7cfdae01e297263364b2`,
  and fetch the 23M weights named there. It is not in the
  fit for this cycle's predeclared posterior pool.

## Data

Use the [original finished score archive](https://www.pgnmentor.com/files.html)
(PGN Mentor Tal.zip) with the exact archived digest. Reconstruct the
score-only split with `research.v7_attack_corpus --archive "$ARCHIVE"
--output "$SPLIT_BUILD"`. Then copy **only** `train.pgn`, `dev.pgn`,
`screen.pgn`, and the provenance manifest to the evaluator's `$SCORES`.
The historical hashes, prior-screen quarantine, and verify-only reserve
metadata are already recorded; do not score or expose the reserve.
Historical scores are consumed as factual completed game moves. No
annotations, contemporary private game records, or showcase sample are
training input.

For the four-player representation sub-study, reconstruct the
[existing nested evaluation corpus](../tal-v7-strategic-representation/report.md)
with `research.v7_repr_corpus --phase5 "$SCORES" --related "$RELATED"
--out "$NESTED"`, then run `research.v7_repr_features --data "$NESTED"
--output "$FEATURES"`. Use the source and artifact hashes in the manifest.
To recreate `$RELATED`, put the manifest-verified Bronstein, Petrosian,
Karpov, Alekhine and Shirov archives in an otherwise empty directory.
Alekhine and Shirov are used only to reproduce prior cross-archive
deduplication and don't enter the nested cohort. Run:

```bash
P=research/benchmarks/tal-v7-final/prep
python "$P/sanitize.py" "$ARCHIVE" "$RELATED"
python "$P/sanitize_expanded.py" "$ARCHIVE" "$RELATED"
```

Check the output hashes of Bronstein-contrast_pre1982.pgn,
Petrosian-train_pre1982.pgn and Karpov-train_pre1982.pgn. Intermediates
are not training corpora; the nested builder retains only eligible
completed factual games. Splits are score/event separated internally,
not certified to be absent from upstream pretraining.

## Commands

From the repository root, set the paths above and `V6`, `OUT` (an
empty output parent), `PAIRS`, and optionally `MAIA`:

```bash
PYTHON='python'
mkdir -p "$OUT"
args=(--assets "$ASSETS" --archive "$ARCHIVE" --corpus "$SCORES" \
      --v6 "$V6" --pairs "$PAIRS" --output "$OUT/ref" --threads 3 --batch 24)
$PYTHON -m research.v7_final_references "${args[@]}" --partition dev --games 20
$PYTHON -m research.v7_final_pool --dev "$OUT/ref/dev.jsonl" --output "$OUT/pool"
$PYTHON -m research.v7_final_references "${args[@]}" --partition screen --games 48
# Optional, uses the independently verified Maia3 source and weights:
$PYTHON -m research.v7_final_references "${args[@]}" --stage maia --maia "$MAIA" --games 48
$PYTHON -m research.v7_final_pool --dev "$OUT/ref/dev.jsonl" \
    --screen "$OUT/ref/screen.jsonl" --output "$OUT/pool"
$PYTHON -m research.v7_final_sequence --data "$SCORES" --assets "$ASSETS" \
    --out "$OUT/seq" --seeds 2 --epochs 2 --batch 12 --threads 2
$PYTHON -m research.v7_final_sequence --data "$SCORES" --assets "$ASSETS" \
    --out "$OUT/seq" --rescore --threads 2
$PYTHON -m research.v7_final_mechanistic --features "$FEATURES" --pgn "$NESTED" \
    --assets "$ASSETS" --output "$OUT/mechanistic" --threads 2
$PYTHON -m research.v7_final_compare --references "$OUT/ref/screen.jsonl" \
    --sequence "$OUT/seq/report.json" --output "$OUT/comparison.json" \
    --alternate "$OUT/ref/screen-with-maia.jsonl"
```

Omit `--alternate` and its path if not comparing Maia. If parallelizing,
run fits only on the designated fit/dev roles; the frozen pool file is
created before any screen results are consumed. The sequence re-score
loads the fixed saved weights and verifies the already-recorded picks.
The compare runner validates the full join on game ID, ply, Fen, legal
support and historical move. Keep the two scopes separate.

## Standalone and tests

`research.v7_final_standalone fixtures` prints all forced opening
sequences. The final audit uses original pinned [counterfactual](../tal-v7-counterfactual/)
and [attack-timing](../tal-v7-attack-timing/) rollout files, plus eight
new games per arm. Replay these new games offline with the manifest's
Stockfish binary, both player colors, 600 nodes, one engine thread and
240-ply cap; for example:

```bash
mkdir -p "$OUT/standalone/new" "$OUT/standalone/reused"
for arm in foundation v6_internal v7_pairs temp_45; do
    python -m research.v7_final_standalone run --arm "$arm" \
       --assets "$ASSETS" --stockfish "$STOCKFISH" --model "$PAIRS" \
       --v6-internal "$V6" --output "$OUT/standalone/new" --nodes 600 --cap 240
done
cp research/benchmarks/tal-v7-counterfactual/measurements.json "$OUT/standalone/reused/p4-measurements.json"
cp research/benchmarks/tal-v7-counterfactual/rollouts.pgn "$OUT/standalone/reused/p4.pgn"
cp research/benchmarks/tal-v7-attack-timing/measurements.json "$OUT/standalone/reused/p5-measurements.json"
cp research/benchmarks/tal-v7-attack-timing/standalone-games.pgn "$OUT/standalone/reused/p5.pgn"
python -m research.v7_final_standalone audit --data "$OUT/standalone" \
       --historical-pgn "$SCORES/screen.pgn" --output "$OUT/standalone-summary.json"
python -m unittest research.test_v7_final_controls research.test_v7_final_sequence -v
```

The [combined PGN](standalone-games.pgn) and aggregates are published as
evidence. The single capped game is explicitly unfinished, not a draw or
a historical training input. The [branch test workflow](../../../.github/workflows/tal-v7-tests.yml)
lists the full regression suite; the [standalone recipe](../../TAL_V7_STANDALONE.md)
documents the retained reference only. Nothing here changes v6.
