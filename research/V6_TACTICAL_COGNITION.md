# Tal v6 tactical cognition — exploratory research

## Purpose
Improve tactical recognition while preserving the original Tal-style policy.
This experiment is intentionally distinct from the earlier historical
imitation, generic style weighting and self-play outcome residuals. It uses
counterfactual chess-rule certificates as supervision, not engine move
preferences, material-only penalties or Stockfish evaluation.

## Implemented
- Freeze the published depth-8/rank-8 v6 research adapter; verify its SHA-256.
- Collect post-opening Tal decisions from disjoint completed historical PGNs.
- Enumerate legal moves and label immediate mating moves, moves permitting
  immediate mate, and checking or quiet mate-in-two certificates covering all replies.
- Train a bounded neural logit residual on native features, with historical
  imitation and KL anchoring to the frozen v6 reference. Matched imitation-only
  controls use the same samples and two fixed seeds.
- Keep unknown moves unknown: speculative sacrifices are not labeled bad
  based on lost material. There is no runtime tactical search in this probe.
- Report historical top-1 and NLL, non-tactical exact matches, avoidable
  mate blunders, mating opportunities, quiet forced combinations, and per-game counts.

## Reproduce in the existing offline research environment
Run the regression tests:
```sh
python -m pytest research/test_v6_tactical_cognition.py -q
```
Then, with the verified v6 adapter, official ChessDS assets, and authorized
non-reserve train/development PGNs already available:
```sh
python -m research.v6_tactical_cognition --assets /path/to/assets \
  --v6 /path/to/verified-v6.pt --train /path/to/train.pgn \
  --dev /path/to/dev.pgn --out /path/to/new-output
```
The script refuses overlapping game splits, excludes matching 12-ply
opening prefixes and board positions from development, checks extraction
against official policy probabilities, and never opens a reserve path.
It records PGN hashes and writes separate safetensors checkpoints.
If there are no informative training examples, expand the authorized
training corpus; do not lower the evidence requirement.

## Validation gates before any promotion
1. Run regression fixtures and independently replay all mating certificates.
2. Confirm enough tactical examples and game-level uncertainty; compare both
   seeds against the frozen v6 and matched controls, not just against one seed.
3. Require fewer avoidable mating blunders and noninferiority in Tal
   historical likelihood and non-tactical decisions. Pre-register numerical
   gates once sample sizes are known; no claims based on tiny counts.
4. Extend supervision to multi-move forced combinations, defensive resources,
   intermediate moves and compensation, using independently verified
   completed-game evidence. The first experiment only covers short mates.
5. Evaluate complete standalone games in isolated environments for authentic
   attack construction, tactical soundness, and calibrated playing strength.
   No live deployment changes and no release without independent validation.

## Status
Source and regression fixtures added. Training and model-quality validation
have not been performed in this session: the model assets and chess runtime
are not available in the local execution environment. This is not a new
validated checkpoint, an Elo estimate or a change to the running API.

## Second implementation pass
The certificate generator now includes quiet preparatory moves, with separate
quiet-mate metrics and an additional regression fixture. Immediate mating
refutations are not suppressed merely because the opponent could claim a
draw. A branch-restricted CPU Actions pilot is configured to run tests,
verify the existing research assets and corpus fingerprints, train both
matched seeds, and publish exploratory evidence. No successful workflow run,
checkpoint training, or playing-strength improvement is established yet.

## First pilot failure and correction
Run 48330192282 passed all five original tests and verified both assets,
then failed during fitting due to a fixed action embedding size of 8192.
The correction derives the embedding size from the native policy output
width, validates every legal index and records the dimension in checkpoints.
A synthetic regression exercises IDs above 8191 and rejects an out-of-range
index. No model improvement is claimed until the corrected run is evaluated.

## Expanded sample
The first successful pilot (run 48331935238) passed six tests and verified
16384 native actions. It contained 123 train and 104 development positions,
only seven and four of which had informative tactical contrasts. The baseline
already avoided mate in all four development threat positions. This is too
small to establish tactical improvement. The next fixed pilot samples up to
160 games and 12 decisions per game per split (up to 1920 each before filtering),
retaining the existing event-separated corpus, no reserve access, both seeds
and matched controls. This is expanded development, not independent final
validation. Aggregate candidate metrics are emitted to the job log as well as
full per-game artifacts. No changes to the running deployment.

## Expanded pilot disposition and failure-discovery redesign
Run 48338603755: 1649 training and 1300 development positions. The baseline
matched 786 historical decisions; tactical seeds matched 762 and 756, and
both worsened likelihood. Every variant avoided immediate mate in all 53
relevant development positions. Reject both tactical checkpoints. The new
experiment audits verified completed v6 standalone losses and historical
policy disagreements with exhaustive two-move mating certificates, including
quiet moves, and records native WDL disagreements separately. It checks
whether a tested alternative escapes the short horizon; this is not proof
of general soundness. Previously scored losses and development records are
failure-discovery material only, never a new independent test set. No model
or service changes are promoted. The audit is a prerequisite to choosing
harder supervision; no new candidate quality is claimed.

## Completed failure audit
Corrected run 48346718054 completed successfully, with nine regression tests
passing. The historical discovery sample covered 356 positions in 62 games:
no selected move allowed a certified opponent mate within two, and five
native WDL disagreements exceeded the diagnostic threshold. The standalone
loss sample covered 127 positions across six completed v6_internal losses;
seven selected moves permitted certified opponent mates and five had a tested
alternative escaping that horizon. There were two native value disagreements
and zero recorded/greedy mismatches. These are selected previously scored
losses, not independent validation or training data. Short-horizon escapes
are not proof of overall soundness. Results support auditing off-trajectory
failures rather than assuming ordinary historical scores provide adequate
tactical supervision. Keep the original checkpoint; no promotion.
