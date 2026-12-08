# Tal v7 final-cycle selection protocol

This is an isolated research branch. The serving code, running Tal v6, and
existing APIs are outside this cycle. No paid compute or public deployment
is authorized by this protocol.

## Reference and scope

The starting reference is the unchanged official ChessDS DSC-150M v1,
native full legal probabilities, native finite history, deterministic
default decoding, and provided configuration. Also test the published
v6 depth-8/rank-8 research adapter, the prior v7 historically matched
history-pairs control, and authenticated alternatives as available:
ChessDS 79M to isolate model scale, and a distinct official Maia
family only if its implementation, artifact integrity and CPU runtime
can be verified. No missing benchmark is an assumed win.

Use Phase5 score-only provenance. Study/tune on the train and dev
roles only. The literal first 48 games of Phase5 screen.pgn are the
common exploratory policy screen, not an earlier unseen final reserve.
If a trained arm is CPU-limited, preselect full post-opening five-decision
windows from that prefix and join *exactly* those rows for all compared
policies. State the two scopes separately. Retain all legal moves, original
prefixes, phase rules, checkpoint hashes and deterministic seeds. No
annotations, showcase optimization, arbitrary game-position advice,
active-game assistance endpoints, or changes to serving behavior.

## Bounded work and ablations

Budget the CPU workspace to two materially different policy hypotheses
and their controls, plus a diagnostic budget for layer probes and frozen
comparators. Caps: 360/150/172 layer-probe anchors (fit/dev/screen), paired
history ablation on those 172 and at most 48 square interventions per
variant; 64 fit/20 dev five-turn games, literal 48 screen games with
one window each when eligible and two seeds for the primary sequence
objectives; one fit-only mixture/calibration pass on up to 20 dev games
plus its unchanged screen; 16 opening families, both colors, one aggregate game
per fixture per listed standalone control. Candidate closed-loop is
conditional on the independent historical advancement gate.
Keep ≤3 threads per inference job, use already-available CPU compute,
and impose a 30-minute elapsed-work ceiling if an auxiliary run stalls.
No unbounded restarts or tuning on the screen. A missing alternative
may be noted rather than substituted with a synthetic claim.

1. **Native last-block continuity** tests whether a dense soft objective
   across adjacent historical decisions changes behavior where per-move
   policy-head fitting failed. Compare parameter-matched single-turn CE,
   ordered sequence, and loss redesign, then paired repeated seeds.
2. **Frozen posterior pooling** tests whether independent strong
   checkpoints provide useful complementary probabilities. Compare
   fitted temperature, global mix, and phase/disagreement-gated mix.
   This does not learn a generic additive residual and is not an
   aggression or engine-value reward. It must do more than improve
   probability calibration to qualify for promotion.
3. **Mechanism**: same-position native layer probes and no-history token
   patches distinguish decodable trajectory signals and history
   dependence from actual policy benefits.

## Advance, validate, or keep the reference

Predeclare historical lower-is-better NLL on all compared decisions plus
late exact three/five-turn streaks. Report exact moves, top probabilities,
off-opening subsets, in-check/endgame guardrails, and pressure/quiet/
persistent/retained-piece/restrain or material proxies separately.
Uncertainty is paired by whole game, opening set, or event sensitivity;
don't treat plies or multiple seeds as independent replicates.

To advance from this exploratory screen, require at least **0.005 nats
lower NLL** and a paired game 95% upper bound below no gain, plus either
**+0.5 pp exact move accuracy** or **+1.0 pp late five-turn consistency**
with independent non-regression evidence on exact accuracy and late
triples. Don't advance if the evidence supports an exact drop worse
than 1 point, or a late-streak drop worse than 1.5 points. Check no
material degradation for defensive and endgame decisions and credible
retained attacking structure/restraint in completed standalone games
using the same openings, opponent and adjudication. Sparse guardrails
may block promotion; no new model is owed by this experiment. A move
difference, better training loss, more model pressure or more wins
doesn't count as authenticity.

The 230-game reserve is unopened by this work unless a *single* candidate
passes both advance checks and standalone safeguards first. To unlock it,
freeze exactly one candidate's implementation, weights/config, decoding,
reference pins, independent validation criteria and evaluation command;
perform one locked game-level comparison without selecting or retuning
against those results. If no candidate advances, keep the reserve sealed
and retain the validated unmodified reference. Don't label it a new Tal
checkpoint or mistake a recipe for a deployed service.
