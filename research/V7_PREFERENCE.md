# Tal v7: preference learning after the capped-reranker failure

[The previous benchmark](benchmarks/tal-v7-counterfactual/report.md) is
negative evidence: v6's initial pressure advantage failed to reproduce,
and targeted and likelihood-only rerankers produced the same decisions.
Here, unmodified ChessDS 150M is the primary reference, with frozen v6
internal and prior v7 paired history as controls. Nothing here changes the
running service or is a promoted checkpoint.

## Diagnostics and candidate designs

- Replay the old exact frozen fit, separating likelihood, weighted pair,
  and L2 gradients at zero and the two fitted solutions. Compare
  finite observed score shifts, the runner-up margin and an optimistic
  per-action-cap oracle. The oracle ignores shared weights and cannot
  predict attainable historical gains. The old objective had ridge
  shrinkage and a logit cap, not explicit KL distillation.
- Separately normalized neural expert: an action encoder, context encoder
  and multiplicative interaction learn two legal-move distributions.
  Do not append a residual to ChessDS logits. Evaluate a Tal-only control,
  a balanced Tal-vs-opponent role objective, coach-vetted choices on top of
  that objective, and a within-pair role-swap placebo. The comparison
  uses immediately adjacent turns in the same game, not identical
  positions, and cannot isolate a unique Tal signature from all
  position-selection confounds. Opponents from scores are not an
  independently verified strength-matched roster.
- Keep the 150M posterior intact when input support, expert confidence,
  or train-only likelihood calibration is insufficient. Otherwise
  mix normalized probabilities. A frozen small fixed-mixture arm is
  diagnostic only; it tests consequences of overriding coefficient
  selection and cannot be promoted on this screen.
- For coach labels, compare legal alternatives on the *same* board.
  After each move, identify up to three candidate defenses at 6,000
  nodes; then verify each defense separately at 1,800 and 7,200 nodes.
  Keep a small number of only history-consistent preferences where both
  budgets corroborate feasible compensation/quiet preparation or avoidance
  of material exposure with at least 100 cp regret. The 150M likelihood
  gate rejects implausible alternatives. These are estimated, not exhaustive
  defenses or intentions. The coach runs only in the fit subset. Neither
  future states nor coaching data enter model inputs in standalone play.
- Selective native-policy-head adaptation tests a different hypothesis:
  adjust a small set of query/key projections on cached 150M hidden
  features, keep the rest frozen, and derive distillation weight from
  foundation confidence. Do not select on the fresh screen.

## Historical and standalone controls

The archive order is hashed and deduplicated against exact and truncated
game scores. Fit samples are drawn from the original first 192 games
and development from the next 32. The 48-game screen after the first 416
excludes the earlier named v7 tests. It cannot certify non-overlap with
upstream pretraining. Compare NLL, exact moves and late sequences
separately. Opportunity-conditioned pressure, exposure and quiet play are
proxies, not proof of actual sacrifice intent or chess strength.

The standalone schedule adds Scandinavian, Pirc, Slav and Dutch opening
families to the eight prior families, both colors, same official 150M
checkpoint and same Stockfish 17.1 referee at 600 nodes and 240-ply cap.
Comparisons reuse old fixtures only when pinned run settings and literal
opening prefixes match. Intervals cluster by game for historical play
and opening family for standalone play. Frames and outcomes are not treated
as independent samples.

### Annotation rights

The published books were not used. [New In Chess's foreword](https://www.newinchess.com/media/wysiwyg/product_pdf/7789_1.pdf#page=7)
explicitly identifies previously unmarked co-annotated games; four aligned
1997 locator rows should retain Tal/Koblencs joint attribution (games
8, 11, 12 and 17), and three rows in game 34 should retain translation/revision
caution. Attribution does not establish a training license. There was no
rights-holder contact, book download, annotation text ingestion or
unverified label supervision.

## Reproduce the expert

Use the CPU dependencies and inputs in [V7.md](V7.md) and
[V7_COUNTERFACTUAL.md](V7_COUNTERFACTUAL.md); `prior-v7.json` is the frozen
prior control published in `research/benchmarks/tal-v7-counterfactual/`.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m research.v7_preference_data --assets assets --archive Tal.zip \
    --v6-internal policy_distill.pt --output data
for part in fit dev screen; do
    python -m research.v7_preference_benchmark collect --partition "$part" \
      --data data --cache cache --output results --stockfish /path/to/stockfish \
      --prior research/benchmarks/tal-v7-counterfactual/prior-v7.json
done
for step in fit score; do
    python -m research.v7_preference_benchmark "$step" --data data --cache cache \
      --output results --prior research/benchmarks/tal-v7-counterfactual/prior-v7.json
done
python -m research.v7_preference_diagnostics --help
python -m research.v7_preference_rollouts --help
python -m research.v7_preference_native --help
```

A pre-screen sensitivity pass used up to two coaching positions per sampled
game, up to 200 positions, and accepted verified same-board attack-vs-quiet
contrasts when the historical move was within 45 cp at both budgets,
the competing move lost at least 90 cp at both, and each candidate's
strongest examined defense was stable across budgets. This is separate
from the narrow material-risk and preparation criteria. Use
`collect --partition fit --broader-coach` to a separate cache, then pass
`--fit-cache` to fit and score with the same dev/screen caches. No grading
or final threshold was changed in response to the screen.

[See the completed diagnostics and benchmark](benchmarks/tal-v7-preference/report.md).
