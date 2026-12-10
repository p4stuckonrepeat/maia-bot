# Tal search recovery: A/B completed, strength measurement unavailable

## Read-first findings

Neither Search nor MCTS is Stockfish-backed. bot/search.py reads the model's
candidate WDL and bot/mcts.py directly reads its value logits. The original
Tal model/loader remain unchanged.

Commit 1e8f6227116eff19f5e795653b705f8f4e06f0e5 explicitly disabled MCTS:
“Tal: calculation and quality filter off, Tal's own moves decide (blunder guard
stays)”. This documents a preference for native choices, not an engine
requirement. Fixed-depth search was already false in that commit's parent;
its original disabling rationale has not been established. Do not invent one.

The runtime was not purely raw policy: existing tal_learned style and opening
books still affected selection. The separate deployed DSC v11 API already has
search and is not configured by config-tal.yml. This patch changes the legacy
Tal-79M Lichess path only; it is not deployed to that API.

## Step 2 baseline

No real games were run. The old fixture enables three Stockfish stages, so a
faithful old-versus-new game comparison contradicts the absolute no-Stockfish
constraint. It was not executed. The exact Tal-79M checkpoint is also absent
from this local checkout. The available DSC weights are a different model and
were not substituted. No new model was downloaded or re-verified.

Baseline Elo delta: **unavailable**. Confidence interval: **unavailable**.
The original fixture is retained, and tests/fixtures/tal-engine-free-baseline.yml
freezes the actual pre-recovery engine-free configuration for later games.
Controlled integration tests are the only proxy; they cannot estimate Elo.

## A: existing neural search restored

Tal enables the existing Search implementation. depth=1 means one reply after
our root move: two plies total. Three native candidates, two replies, four
maximum model calls, one-second soft budget. Search still skips policy-obvious
positions and clocks at or below 30 seconds; existing selection handles these.
MCTS stays off: running both would add cost without evidence of benefit.
The Tal-only subclass uses the existing value search, aborts incomplete work,
and restores full board history even when interruption occurs during recursion.
The deadline cannot interrupt an indivisible neural call; total latency can
overshoot by that call. No second depth controller was added.

## B: minimal safety only

After selection, examine the chosen move and existing candidates:

- Reject a proved opponent mate in one, including checking sacrifices.
- Reject an opponent's legal capture of a non-pawn piece when no legal immediate
  recapture of that capturer exists AND material falls below the pre-move balance.
  This avoids penalizing a favorable material-winning exchange.
- Exempt the material veto when the move checks or increases attack-map pressure
  on the enemy king ring. This is a permissive compensation proxy, not a proof
  the attack is sound; attack maps can include pinned pieces.
- Prefer the first completely checked existing candidate. If the 1,024-node /
  20ms soft budget expires or no checked alternative exists, retain the original
  choice and log that no verified replacement exists. Untested moves are never
  described as safe. Therefore this bounded floor does not guarantee avoidance
  of every mate or hang. It is not full exchange evaluation or a tactics layer.

No new style, fork/pin detector, human-likeness or timing tuning was introduced.

## C: results and their limits

101 Python regressions passed, including five new recovery tests. Controlled
cases: known mate-in-one blunder corrected; unrecapturable queen blunder
corrected; quiet move unchanged; exhausted search restores history and falls
back; native WDL continuation rejects a higher-prior losing candidate in favor
of the lower-prior alternative. The existing isolation tests remain tied to
the frozen engine-removal baseline, not the intentionally changed search config.

These are constructed tests, not independent historical positions or games.
Real-game recovery Elo delta: **unavailable**, CI **unavailable**. There is no
claim search has recovered the old engine-assisted strength. The requested
paired-clocked measurement is incomplete; fabricated score/error bars would
be misleading. Do not begin style tuning on these results.

## Scope and next step

Hikaru config, book and personality files are byte-unchanged. Shared main.py
selects the Tal search subclass and safety ONLY when tal_recovery.enabled is
true; all other personalities keep their original code path. bot/search.py,
bot/mcts.py, model, books, timing and style are unchanged. No new dependencies;
python-chess plus existing project dependencies only; project AGPL-3.0 retained.

Run: python -m unittest tests.test_tal_recovery tests.test_tal_engine_free -v

Highest-leverage next action: obtain the exact existing Tal-79M checkpoint and
run complete paired clocked recovery-versus-frozen-engine-free games. Keep the
Stockfish-assisted fixture as archival evidence, never silently relabel an
engine-free projection of it as the original opponent.
