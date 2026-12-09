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

## Verified results — 2026-12-09
Run 48347865610 succeeded (four tests). Fit: 109 positions/32 games;
development: 99 positions/31 games. Root top-eight coverage 96/99;
shortlist coverage 86/99; mean reply policy coverage 90.74%.

| Arm | Exact matches / 99 | Conditional NLL |
|---|---:|---:|
| Native policy | 54 | 0.847767 |
| Fixed style | 53 | 0.865435 |
| Fitted style | 54 | 0.847695 |
| Native value | 54 | 0.847508 |
| Reply evidence | 54 | 0.844437 |

Reply evidence improves conditional NLL by 0.003330 nats but not exact
accuracy. No sampled reply mates in any arm; no demonstrated tactical gain.
Historical WDL MSE 0.059862 is identical because it measures the historical
move forecast, not the selected move. Mean native reply drop is negative
and nearly identical across arms; it is not evidence of improved tactics.
Decoding run 48347259914 succeeded (two tests): 162 positions/32 games,
41 repeated inferences with identical distributions, expected independent
sampling disagreement 52.64%, native top accuracy 55.56%, fixed style
53.09%, styled sampling expected accuracy 45.07%, top-eight coverage 96.91%.
Do not infer deployed identity or independent historical generalization.
Separate ChessDS failure audit 48346718054 succeeded (nine tests): seven
short mate refutations in 127 selected loss positions, five with tested
escapes; zero in 356 historical positions. These are different checkpoints
and cannot establish a tactical defect rate for Maia. No promotion.
Decision: retain original weights. Do not tune again on this development
sample or claim stronger play. A future independent completed-game study
would need genuine off-trajectory Maia losses and uncertainty estimates.

## Fixed-policy replication preregistration
The first audit provides promising but small-sample evidence of historical
imitation loss under weighted random sampling. A separate fixed-policy
replication uses up to 128 games and eight post-opening anchors per game,
restricted to the explicitly non-reserve 464 legacy scores and excluding
previous Maia diagnostic games, normalized event groups and opening prefixes.
No new parameter fitting. Compare native top rank, fixed style rank, and
analytic expected styled/native sampling accuracy. Require the paired 95%
bootstrap interval for native minus styled sampling to exclude zero at both
game and event cluster levels to count as replication. Report coverage and
repeat consistency. This gate establishes historical imitation only, not
Elo, tactics, independent upstream holdout, or deployment identity.
No individual recommendations, weights or service changes exported.

## Compensation evidence ablation
The first reply-evidence probe did not improve exact historical accuracy.
The next bounded study separates expected material exposure, attack pressure,
opponent pressure, and exposure/pressure interactions across the same four
probable replies. Compare native, fitted style, native value, reply evidence,
and added compensation evidence on a fixed candidate shortlist, with event-
separated fit/development and paired game/event bootstrap effects. Only the
non-reserve legacy subset is eligible; prior Maia diagnostic selections are
excluded. The replication and new study can share legacy games; neither is
an independent final holdout. Require at least 25 exposed development positions
before interpreting that subgroup. Pressure counts and WDL are uncertain
proxies, not proof of tactical compensation. Do not promote anything based on
this diagnostic alone. Export only aggregate results, no weights or moves.

## Replication and compensation results
Run 48356755479 passed its preregistered historical replication gate:
876 nonbook positions, 128 games, 87 event clusters. Native and styled
argmax both 55.251%; styled expected sampling 44.087%, native sampling
43.791%. Native minus styled sampling +11.164 pp; game-cluster 95%
interval +9.048 to +13.308 pp, event-cluster +9.003 to +13.193 pp.
All 110 repeated distributions were identical. No evidence that fixed
style beats native in this sample. Run 48358027014 passed four tests,
with 600 fit and 276 dev positions. All fitted arms and native matched
149/276, including 11/22 on exposure cases. Compensation conditional
NLL 0.787797 versus reply-only 0.788286, but the paired exact difference
was zero and the exposure gate failed (22 rather than 25). No promotion.
Independent report e7f5d2c84ff49110676238a7ac44e70b0b9d90b2 supports
separating sampling and style. A new isolated standalone ablation branch
 tal-v6-independent-ablation reuses that framework to compare fixed
sampled/styled deterministic/native deterministic arms at 600 nodes,
with a second seed. No new runtime policy or service changes.
