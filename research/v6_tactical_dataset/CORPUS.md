# Offline tactical corpus: completed scores and split protection

`corpus.py` builds two game-level roles from the pinned public PGN Mentor
Tal archive and the already established **Phase 5 train** source. The
separate 230-game reserve is not opened and supplies no fixtures. This
new evaluation is v6-specific; some source games may have been used in
earlier v7 diagnostics and upstream Maia exposure cannot be certified.

The original v2 fine-tuning protocol replays to 1,928 train, 263 dev,
and 239 test IDs with the published split fingerprint. Admission
requires original v2 test membership, removes the 59-game published
test benchmark and historical/tactical fixture IDs from the existing
independent v6 evaluation, and rejects exact/truncated/long-prefix
aliases against these archived comparisons. It also checks legal
completed standard starts, an explicit result, at least 40 plies,
and nonempty historical event/site/year. All names remain ordinary
historical match metadata, not neural inputs.

A fixed seed assigns connected groups of same normalized site/year
or first 24 UCI plies intact to one role. Selection uses only game
metadata and deterministic hashes. Both roles have identical decade,
Tal color and W/D/L cell counts. This stricter site/year grouping
also implies disjoint normalized event keys. Transposed FEN/short
opening overlap and untracked archive aliases are not ruled out.
Always split archive-book FEN matches from out-of-book model metrics.

The run retained 90 qualifying source games and locked 24 per role
(12 wins, 7 draws, 5 losses; 10 White, 14 Black in each). Distinct
normalized site-years: 16 development, 17 evaluation. Years:
1958–1990 development and 1954–1991 evaluation. Seven evaluation
games share the first 12 plies with an original v2 training game
despite no game/long-prefix overlap. No evaluation membership list
was exported. The local PGN is reserved for the single frozen
qualification, not for teaching, demos, or public per-position claims.

## Reproduction

```bash
PYTHONPATH="$PWD:$DEPENDENCIES" python -m research.v6_tactical_dataset.corpus \
  --archive "$ASSETS/Tal.zip" \
  --phase5 "$PHASE5_SCORE_CORPUS" \
  --evidence research/v6_independent/evidence \
  --out "$PRIVATE_OUTPUT" --games-per-role 24
```

Pass `$PRIVATE_OUTPUT/manifest.json` to the offline tactical selector.
Its `parts.development` and `parts.evaluation` entries provide basenames,
SHA-256 digests, counts, and aggregate composition. The public evidence
can include that manifest, not the qualification PGN or individual game
IDs. Source is score-only; no annotation use or distribution approval
is inferred from archive availability. No live service or inference
side effect occurs during construction.
