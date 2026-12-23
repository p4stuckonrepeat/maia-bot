# Fixed practice-profile style

The ChessDS trainer reranks a small eligible pool, it does not search for historical continuations. In this branch the two profiles already had different built-in formulas. The patch makes their coefficients and tolerances explicit in the two profile YAMLs. No strength setting is a measured playing Elo.

| Wire profile | Max practice preset | Config | Existing WDL tolerance |
|---|---|---|---|
| hiraku (Nakamura) | 3200 / bullet | config-hikaru.yml, chessds_style | 0.010 |
| tal | 2720 / rapid | config-tal.yml, chessds_style | 0.060 |

The weights map holds that profile's style coefficients; the legacy_weights map preserves other targets and time controls. A lower, account-clamped request does not activate the max-only correction. The no-session userscript is deliberately still routed to its original DSC reference rating and sampling K. Explicit custom strength uses a different DSC input. Never mix those paths in an evaluation.

At move 9 or later, offer_tilt is the bounded change in a candidate's log weight if the moved non-king piece is attacked by a cheaper opposing piece, after accounting for a capture on the destination. Pinned attackers count. This reproduces the geometric proxy in tools/style_audit.py, not a forced sacrifice, a quality error, or a WDL estimate. The conventional tactical feature tal_material_offer is different. Terminal positions, forced/singleton pools, scheduled errors, and book bypasses retain their existing handling. Style weights are applied only before the pre-existing outcome checks and final selection. The controls for band sampling, timing, budgeted mistakes, and failure rates are unchanged.

## Release gate

The separate offline evidence package's profile_style_gate.py compares matched historical decisions and full policy probabilities, separately for each profile. Run that bundled audit on a JSONL file of paired train/holdout decisions (schema in its docstring). It reports the unweighted RMS Hellinger distance over material offer, check, capture and quiet coverage; lower is closer. A per-game bootstrap checks change in distance and the held-out offer gap against the predeclared ±0.25 percentage point equivalence margin. Sparse, biased or absent samples cannot pass. The gate is offline: it never changes an in-game move or a band roll.

The retained historical archive counts in docs/style-reference.json describe career samples, not verified bullet or rapid status. Report them beside, not in place of, time-control-specific tests. Even perfect matching on these four rates would not prove player identity or playing strength.

## Local verification

From this checkout, with the corresponding Python dependencies and pinned DSC checkpoint available:

    REAL_DSC=1 python -m unittest -q profiles.test_fixed_profile_targets profiles.test_tal_conditional_prior profiles.test_tal_conditional_independent tests.test_style_audit profiles.test_dsc_behavior profiles.test_dsc_budget profiles.test_dsc_native profiles.test_dsc_personality profiles.test_dsc_middlegame profiles.test_dsc_policy

The accompanying empirical package records exact source archives, selectors, splits, weights and pass/fail results, including unsuccessful challenger configurations. Do not equate proposed weights with weights accepted by the release gate.

## Tal conditional ordinary-move prior

The release config enables this bounded fit on its audited request shape only. The narrow candidate applies only to the audited
legacy **computer-practice** request: Tal 2720 / raw rapid, exact FEN-only
history, instant-book mode, no session/account/clock/custom strength, previous result, alternate pipeline or
additional Maia prior, and the original legacy K=400 sampling. It is
automatically bypassed before move 9, in book, on a scheduled move, on
other targets/controls, or when the value check is unavailable. Neither
candidate eligibility, native compensated-gift score, original WDL gate,
timing/session/error schedule, nor rating conditioning is changed.

The nine bounded coefficients in config-tal.yml are the frozen ordinary
motif fit on the previous 700 mixed-career Tal games (5,252 decisions).
The exact frozen candidate was tested on 175 additional, game-disjoint
mixed-career games (1,909 positions). Nine-axis matched-position style
distance decreased .019977 -> .016927; historical-move conditional
negative log likelihood 1.046050 -> 1.041469. Game-clustered 95% delta
intervals exclude zero for both. The predeclared relative fixed-pool
style/engine-quality noninferiority gate passed, but the stricter
absolute offer-equivalence gate did **not**: historical geometric offer
frequency 1.4667%, before .4431%, after .4375%; the separate native
compensated-gift proxy also slightly declined (.540% -> .519% against
historical .943%). This is a partial broad-motion style improvement,
not a verified improvement in sacrifice fidelity or performance Elo.
The archive does not establish a rapid-specific sample or upstream
checkpoint training independence. The independent chess evaluator was used only by the offline quality audit; no evaluator or model dependency was added to this style path.
