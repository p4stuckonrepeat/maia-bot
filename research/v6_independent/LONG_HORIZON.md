# Native neural continuation experiment

The completed principle-learning probe did not improve longer-term
initiative or defensive-relief classification. A new experiment isolates
whether following the original neural policy over several moves improves
closed-loop behavior, before considering learned plan objectives.

Fixed official DSC-150M v1, no book, no new weights, no arbitrary
aggression. Three native root candidates, two probable initial
defender responses; after that, one deterministic native continuation
per line. Compare 2 and 6 total plies. Evaluate terminal outcomes by
rules and nonterminal outcomes with the same model's native WDL,
root-player perspective. Equal weight on conditional expected and
worst sampled reply score, shrunk toward neutral by observed reply
mass. Fixed +/-0.5 nat correction on root top three, preserving their
total mass and leaving all outside probabilities unchanged. No engine
is called in the decision path. This is a limited neural continuation
hypothesis, not exhaustive defense, proof of compensation or actual
human thought. Six plies remain a short tactical horizon; if results
justify it, investigate 8–16-ply trajectory supervision separately.

48 new standalone games planned: both horizons, both colors of six
existing independent-framework openings, 2400/9600-node opponents.
Use the same pinned Stockfish binary solely as the opponent, same
seed, cap, checkpoint and opening starts. Pair against exact prior
native and latent controls, and compare the two horizons directly.
Record unfinished trajectories as unresolved. No Elo claims or
strength promotion based on a single small sample. Historical
authenticity and independent compensation/defense validation remain
required. Do not mix the learned readout into this ablation; it would
confound the horizon effect. No existing local practice build, original
weights, reserve, APIs or deployments changed.
