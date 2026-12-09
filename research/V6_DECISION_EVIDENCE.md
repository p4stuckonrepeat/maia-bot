# Tal v6: decision evidence study

The live-source selector samples style-weighted Maia candidates, while the
previous short-mate residual experiments used a different ChessDS research
checkpoint. This study targets the exact published Maia checkpoint referenced
in the inspected API and preserves both the API and all deployment branches.

The pinned Maia source already estimates post-candidate WDL from the mover's
perspective. Study whether that signal agrees with historical Tal decisions
and remains stable after a limited set of plausible opponent replies. Compare
five arms on the same shortlist: native policy, fixed style, fitted style
control, native value evidence, and reply-conditioned evidence. Fit a small
regularized preference probe on complete historical game records only,
evaluate on disjoint event/site/year groups, exclude common opening prefixes
and sampled board overlap, and report exact move accuracy, candidate coverage,
conditional likelihood, reply coverage and predicted outcome diagnostics.
No weights or individual move predictions are exported.

This is not a proof of tactical soundness: Maia WDL is a human-outcome
forecast; four likely defensive moves are not exhaustive; conditioning on
opponent ratings differs in the existing wrapper; the historical archive may
overlap upstream training. The diagnostic is not an Elo benchmark or a
promoted decision algorithm. If the reply evidence does not generalize,
retain the original policy and investigate actual completed losses rather
than adding generic aggression. Any promotion would require independent
standalone validation of tactical reliability and style.

All runs are branch-restricted and offline. No external chess engine or
live analysis endpoints are added. 
