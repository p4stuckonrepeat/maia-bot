# Tal v7: test representation quality before move adaptation

[Tal's attack-timing audit](benchmarks/tal-v7-attack-timing/report.md)
measured extremely few strict quiet, coherent, three-reply attacks. This
phase tests denser trajectory information rather than modifying legal
move logits. **Frozen ChessDS 150M and default decoding stay fixed.**
The 230-game reserve is not opened and there are no deployment changes.

## Corpus and controls

Use completed legal score-only PGNs from the same authorized source,
retain Tal, Bronstein, Petrosian and Karpov, remove focal-player
head-to-head games and exact/truncated copies, and separate normalized
event/site/year groups. The four-player experiment is nested entirely
within the earlier Phase5 training-event allowlist, not a new globally
untouched Tal holdout. The event split is inspected for metadata support,
not move or forecast outcomes. Exact five-year-by-color game totals
are balanced by player within each split. The earlier external Tal-only
dev and screen stay separate, and the 230-game reserve isn't read.
Spassky and Korchnoi availability is audited against prespecified
common-support floors instead of treating extra archive volume as matched
evidence. Only factual game scores are ingested, never annotations.

Historic Elo is incomplete and non-random. Expose both ratings, missing
flags, era, side, opening-family, position and mobility controls; run
metadata-only, current-position, no/shuffled/wrong ID, scrambled history,
and rating/era-excluded sensitivity. There are not enough exactly matched
rated games to declare a historical strategic signature. Input pressure,
material and opening are estimated from the board before the mover acts,
not later outcomes.

## Dense self-supervision and probes

Actor-relative 8-turn history, standard piece-slot lineage reconciled
through captures, en passant, both castling directions and promotion.
A piece retains its starting-square identity; no direct player ID or
event names enter these vectors. There are 24 global dimensions and
32 stock piece slots × 6 features including presence, coordinates, age
and participation. Explicit confounds are passed separately. Replayed
future boards yield 12 dense changes at one, two, and four actor turns:
king-ring pressure/counterpressure, retained pieces, passed and weak
pawns, king cover, initiative trajectory, material, and pressure while
still behind material. These are geometric/material trajectories, not
compensation soundness or private intent. Mask nonexistent future turns,
retention without initial pieces, and deficit pressure without an actual
sustained deficit. The anchor sampler doesn't require future availability.

Train a small two-level temporal encoder on dense future features, then
freeze it and fit player-conditioned FiLM/readout heads. Compare with
the same latent budget fed last-position-only or time-scrambled inputs;
compare explicitly correct player ID with no, wrong, and whole-game
shuffled labels. There is no action prediction or reranking head.
Separate linear identity probes compare current-position plus metadata
against residualized temporal/lineage or learned representations.
Aggregate to game decisions; use event-cluster sensitivity and a
prespecified common rated subset. Recognizing a player does not by itself
show that the representation forecasts their distinctive choices.

The frozen ChessDS comparison extracts pinned FP32 native final
LayerNorm square tokens and pools/projection-samples a small fixed
96-dimensional vector. Fit dev-selected ridge probes on identical
labeled boards and masks, with simple position controls, pooled native
features, handcrafted histories or learned latents held against their
matched controls. This tests incremental linear predictability for this
pooling, not what's impossible for all decoders of the full 150M model.

[Behavioral stylometry](https://arxiv.org/abs/2208.01366) motivates the
held-out identity test and [AlphaZero concept probes](https://arxiv.org/abs/2111.09259)
motivate controlled linear reads from frozen chess representations.
Neither is evidence that a detectable identity signal is useful for
move choice.

## Reproduce

Use the CPU dependencies and official assets in [V7.md](V7.md).
```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m research.v7_repr_corpus --help
python -m research.v7_repr_extra --help
python -m research.v7_repr_features --data data --output features
python -m research.v7_repr_model --train features/train.npz --dev features/dev.npz \
    --screen features/screen.npz --out models/lineage
python -m research.v7_repr_model --train features/train.npz --dev features/dev.npz \
    --screen features/screen.npz --out models/global --global-only
python -m research.v7_repr_model --train features/train.npz --dev features/dev.npz \
    --screen features/screen.npz --out models/global-no-era-rating --global-only --drop-era-ratings
python -m research.v7_repr_identity --data features --latent-dir models/global --output identity.json
python -m research.v7_repr_external --features features --models models \
    --external data/external_tal_screen.jsonl --output external
python -m research.v7_repr_chessds --help
python -m research.v7_repr_sensitivity --help
```

[Measured representation results and label sensitivity](benchmarks/tal-v7-strategic-representation/report.md).
