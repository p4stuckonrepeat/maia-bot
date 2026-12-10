# Tal v11 research protocol

Baseline: frozen v10 commit `36b602851acc86b8caed047578d900c9366838e2`.
Candidate decisions use the frozen, verified DSC-150M v1 foundation and its
native WDL head. No Stockfish participates in selection or training labels.

## First hypotheses

1. v10 changes search budgets by mode but always passes the model's default
   **classical** context. v11 explicitly conditions every prediction on the
   selected time control. This corrects the input contract; it does not prove
   authentic Tal blitz/bullet behavior.
2. v10 samples several defensive responses but follows only its first own
   continuation. v11 explores a second plausible own continuation at the most
   ambiguous nodes, then tests counterplay. A bounded native policy prior
   decides between alternatives. Checks, sacrifices and errors receive no
   arbitrary bonus. Completed shallower results survive budget exhaustion.
3. Optional draw claims are choices. At a claimable node, its owner can secure
   at least a draw; a winning player can continue. Automatic endings remain
   terminal. Repetition history is retained throughout.

## Reference statistics

Use official Chess.com Advanced Stats and Lichess Insights categories as
measurement references, not target accuracy quotas. Produce a reproducible
Tal profile by phase, color, result, period and ECO family from completed
archival games, including draws and losses. Report denominators and game-level
uncertainty. A material offer is only a geometric proxy, not a sound-sacrifice
annotation. No archival clocks means no invented thinking-time distribution.
Missing historical time-control labels prevent a genuine Tal-per-mode target.

Official references, retrieved 2026-12-10:

- https://support.chess.com/en/articles/8708925-what-is-insights-on-chess-com
- https://support.chess.com/en/articles/15451190-how-do-i-use-advanced-stats
- https://lichess.org/@/lichess/blog/chess-insights/VmZbaigA
- https://lichess.org/page/accuracy

## Evaluation and promotion

- Keep original game-hash train/validation/test partitions; acknowledge their
  prior research exposure and unknown foundation pretraining overlap.
- Fit on train only. Development screening uses validation games, with exact
  positions and first-24-ply opening prefixes disjoint from fitted data.
- Before any subsequent fit, freeze a new game-level qualification manifest
  excluding every previously evaluated game recorded in available manifests.
  Hash selection, not model success or motifs, determines eligibility.
- Compare v10 and v11 on identical histories. Report top-1 Tal move agreement,
  move NLL, consecutive 3/5-decision agreement, and phase/category failures.
  Cluster confidence intervals by game; positions within games are dependent.
- Ablate mode conditioning, own-side branching and draw-claim treatment. Do
  not attribute an input/context fix to improved learned neural weights.
- Run complete paired autonomous games, both colors, fixed opening families,
  every time mode, with honest unfinished-game and draw-claim reporting.
  Unrated mirror arenas cannot establish a Chess.com/FIDE Elo.
- Promotion requires a qualification NLL improvement of at least .005 nats,
  nonnegative top-1 and 3/5-decision changes, no phase drop exceeding 2 pp,
  and nonnegative paired standalone score with no increase in tactical losses.
  Confidence intervals crossing zero mean inconclusive, not established gain.
- Never tune an error rate, random blunders, delays, or detector-specific
  threshold. Statistical resemblance does not establish undetectability.

The v11 branch is experimental until these checks support promotion. v10's
live service remains the baseline while experiments run.

## Bounded neural hypothesis, frozen before its results

Train rank-4 residual adapters in the final two transformer blocks and policy
query/key projections. Use up to 12,000 post-opening training decisions, sampled
as consecutive own-decision segments by game hash. Optimize mean historical
cross-entropy plus .2 times the worst NLL in each intact three-decision sequence,
with policy KL weight .2 and WDL KL weight .5 against the unchanged foundation.
AdamW learning rate 1e-4, weight decay .02, maximum two epochs/two training hours.
Training seed 110012 and shuffle seed 110013. No engine-derived move labels.

Development validation uses at most 300 original validation positions, with
training games/opening prefixes/exact FENs excluded, and the same sequence/phase
gates above. A saved adapter remains experimental; frozen qualification and an
autonomous/tactical check must precede deployment. Earlier sequence experiments
did not establish an authenticity gain; this is a new bounded hypothesis, not a
presumed solution. Time-control labels are missing, so training explicitly uses
classical context and establishes no authentic bullet/blitz timing behavior.
