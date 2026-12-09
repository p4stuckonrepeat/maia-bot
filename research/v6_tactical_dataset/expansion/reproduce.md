# Reproduce the development expansion

Use the same [pinned checkpoint, ChessDS distinction, Maia3 implementation,
archival source and Stockfish binary](../reproduce.md) as the existing
branch. All runners are offline, using legal completed historical games.
No weights, server or deployment actions are involved. Use Python 3.12,
python-chess 1.11.2, NumPy 2.3.5 and CPU PyTorch 2.8 with the pinned Maia3
runtime. Select a fresh `$OUT` directory outside the checkout; set
`$ARCHIVE`, `$PHASE5`, `$CHECKPOINT`, `$SF` as in the original guide.

```bash
EXP=research.v6_tactical_dataset.expansion
BASE=research/v6_tactical_dataset
mkdir -p "$OUT"
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
python -m "$EXP.corpus" --archive "$ARCHIVE" --phase5 "$PHASE5" \
  --evidence research/v6_independent/evidence --frozen "$BASE/corpus-manifest.json" \
  --out "$OUT/corpus"
C="$OUT/corpus"
python -m "$EXP.motifs" --data "$C" --book book-tal.json --output "$OUT/motifs" --quota 100
python -m "$EXP.verify_motifs" --fixtures "$OUT/motifs/motifs-development.jsonl" \
  --report "$OUT/motifs/motifs-summary.json" --stockfish "$SF" \
  --per-category 100 --workers 2 --out "$OUT/motif-referee"
# Supplement cases using identical motif predicates; do not re-score existing fixture IDs.
python -m "$EXP.motifs" --data "$C" --book book-tal.json --output "$OUT/motifs-wide" --quota 225
python -m "$EXP.motif_followup" --base-fixtures "$OUT/motifs/motifs-development.jsonl" \
  --base-referee "$OUT/motif-referee" --wide-fixtures "$OUT/motifs-wide/motifs-development.jsonl" \
  --wide-report "$OUT/motifs-wide/motifs-summary.json" --stockfish "$SF" \
  --out "$OUT/motif-followup"
python -m "$EXP.sacrifices" --pgn "$C/development.pgn" \
  --pgn-sha256 "$(sha256sum "$C/development.pgn" | cut -d ' ' -f1)" \
  --manifest "$C/manifest.json" --membership "$C/development-membership.json" \
  --book book-tal.json --stockfish "$SF" --out "$OUT/sacrifices" --limit 540 --workers 2
cat "$BASE"/development/development-fixtures-*.jsonl > "$OUT/prior-development.jsonl"
python -m "$EXP.unsound_actual" --pgn "$C/development.pgn" --manifest "$C/manifest.json" \
  --membership "$C/development-membership.json" --book book-tal.json --stockfish "$SF" \
  --exclude "$OUT/sacrifices/sacrifices-fixtures-00.jsonl" \
  --exclude "$OUT/sacrifices/sacrifices-fixtures-01.jsonl" --exclude "$OUT/prior-development.jsonl" \
  --out "$OUT/unsound-actual" --limit 200 --workers 2
python -m "$EXP.negatives" --corpus "$C" --checkpoint "$CHECKPOINT" --stockfish "$SF" \
  --cap 480 --batch 16 --out "$OUT/hard-exact"
python -m "$EXP.negative_screen" --corpus "$C" --checkpoint "$CHECKPOINT" --stockfish "$SF" \
  --prior "$OUT/hard-exact" --cap 3800 --batch 24 --threads 4 --out "$OUT/hard-wide"
python -m "$EXP.negative_screen" --corpus "$C" --checkpoint "$CHECKPOINT" --stockfish "$SF" \
  --prior "$OUT/hard-exact" --prior-wide "$OUT/hard-wide" --cap 3600 --batch 24 --threads 4 \
  --out "$OUT/hard-wide2"
python -m "$EXP.release" --corpus "$C" --motifs "$OUT/motifs" --motif-referee "$OUT/motif-referee" \
  --motif-followup "$OUT/motif-followup" --motif-panel "$OUT/motifs-wide/motifs-development.jsonl" \
  --sacrifices "$OUT/sacrifices" --unsound "$OUT/unsound-actual" \
  --negatives "$OUT/hard-exact" --extra-negatives "$OUT/hard-wide" --extra-negatives "$OUT/hard-wide2" \
  --prior-development "$BASE/development" --out "$OUT/public"
python -m unittest discover -s "$BASE/expansion" -p 'test_*.py' -v
```

The expansion corpus reconstructs protected identities in memory
for exclusion only; it does not read their original files or
return those rows. The publisher separately excludes original v2 test
rows from training-ready development downloads, even when their
archival checks contributed to counts. Record the generated corpus and membership
digests, not membership of any protected games. The new sealed
scouting distributions may only be used to shortlist prospective
candidates; the adjudicator is passed the frozen legal roots
without model scores.

The published shards use the parent fixture schema, not its trained
checkpoint or live interface. To try the unchanged independent
framework, concatenate any one development category's shards with
`gzip -dc` and follow its [reference, referee and metrics steps](../reproduce.md).
Do not combine all categories without deduplicating by board and
game/ply. New results belong to development. The second exact-policy
check, thresholds and budgets are defined in the protocol, not chosen
from qualification outcomes. The reports disclose bounded search
and uncertainty rather than turning missing evidence into a result.
