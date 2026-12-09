# Tal principles as learnable objectives, not style bonuses

Historical motivation: Tal's own retrospective accounts in *The Life and
Games of Mikhail Tal* and his translated 1987 TV interview
(https://www.chess.com/blog/Spektrowski/mikhail-tal-tv-interview-in-1987)
describe opponent-specific practical choices and willingness to play
quietly, rather than indiscriminate attacking. Grandmaster commentary
on sacrifices and lasting initiative:
https://www.chess.com/article/view/tals-sacrifices-explained.
These sources motivate hypotheses, not permission to redistribute book
annotations or infer private intentions. Use only archived completed scores.

1. Initiative over material: sustained pressure at 4/8 and 12/16 plies
   is a separate outcome from material loss. Neither is a policy bonus.
2. Quiet buildup before attack: condition on an actual quiet move with
   less than two immediate pressure units gained, predict subsequent
   sustained pressure rather than immediate checks or captures.
3. Defense and counterplay: condition on pre-move opponent ring pressure
   of at least two covered squares, predict sustained relief at 4/8.
4. Sound sacrifices: prior viability and strict H6 compensation labels
   remain distinct from the new material-deficit target. Never train
   the model to lose material merely because Tal did.
5. Practical difficulty, adaptation to defenders, zwischenzugs,
   restraint and counterfactual planning require additional evidence;
   no automatic complexity or aggression reward. Practical human
   defense difficulty is not established by the number of legal moves.

The workflow imports the verified 701-board public development release.
Five grouped folds join all games, site/year, exact position and
24-ply prefix aliases before fitting. Frozen DSC-150M child latent
features are compared to geometry/native likelihood/WDL controls.
Future trajectory data is used only in labels; missing horizons censored;
contradictory duplicate targets removed. Publish task support and
held-out discrimination, no individual predictions or fitted weights.
No integration into the pending practice build. Improvement must
generalize to genuinely independent data before a principle becomes a
playing-policy objective. Neither this run nor the viability classifier
establishes that a model reasons as Tal did.

Experimental readout training in run 48371720084 succeeded: 1,140 fit
rows, 227 holdout rows, latent AUROC 0.9697, geometry 0.9636; all three
arms prefer 100/101 registered viable-vs-refuted pairs. Arena in progress
at time of this preregistration. The pairwise ceiling motivates learning
richer trajectory targets rather than further increasing viability weight.
