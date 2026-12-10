# Tal-only engine removal and constraint audit

## Implementation choice and scope

The requested file names identify the legacy config-driven Lichess bot. Its
Tal configuration loads maia3-79m / tal-79m.pt. No weights, loader, checkpoint,
ratings, temperature, sampling, timing, search or books were changed.

`engine_free: true` prevents engine construction at startup and bypasses every
engine-backed postprocessor even if an old enabled flag is restored by live
settings. The existing external-engine class remains for other personalities.

Shared code changed: `bot/main.py`, in two places only: engine construction /
cleanup, and the early return before postprocessing in `pick_move`. A missing
or false engine_free flag follows exactly the former branch. Hikaru has no
such flag. config-hikaru.yml, book-hikaru.json and all personality files are
unchanged. No live service was deployed or game played for this change.

## Removal list

- Startup unconditional Guard()/Stockfish process: bypassed for Tal.
- tal_rules2: disabled; its engine-ranked natural candidates, Stockfish quality
  weight and worse-position engine discount cannot run for Tal.
- brilliant: disabled; sound/speculative sacrifice engine evaluations and PV
  tests cannot run for Tal.
- guard: disabled; before/after engine scores, vetoes and engine fallback moves
  cannot run for Tal.
- assist quality filter: already disabled in the original Tal configuration;
  now also unreachable through the engine_free gate in every game.
- Guard.close(): called only when an engine was actually constructed.

Offline studies and the other personality's optional engine code were not
removed: they are not Tal's runtime decision path.

## Bullet isolation: what is and is not proved

The legacy path has no Bullet/Blitz/Rapid dispatcher. All use the same Tal
configuration (which normally accepts clocks from 180 seconds upward).
Consequently the engine-free gate applies uniformly, including a Bullet game
if one reaches this code. No new mode classifier or detector was introduced.

`tests/test_tal_engine_free.py` checks complete before/after YAML equality
except engine_free and the three enabled flags. It executes the actual
pick_move method over three fixed positions and twenty paired seeds, with
controlled policy and engine-stage doubles. The new path matches the former
path with its guard absent; enabled old stages are the only post-model branch
that can change a choice. This checks integration without loading the model.

This is NOT a real-neural before/after Bullet match. There is no existing
Bullet-specific two-ply configuration in this path to test. Exact multi-turn
RNG-state equivalence also cannot be asserted: the former engine pipeline
consumed extra random draws and could request additional sampled model calls.
The removal eliminates those draws/calls. Thus **the requested literal
confirmation “bullet delta = quality-filter removal only” is not established**:
three other engine stages were active, and must also disappear to satisfy
NO STOCKFISH. The chosen tradeoff removes all external-engine processing,
while freezing every non-engine setting and book. No new safety filter was
added, since that would be another Bullet behavioral change.

## Existing depth dynamic

The legacy bot has optional fixed-depth Search and bounded MCTS, both disabled
in config-tal.yml. Neither is the asserted within-game 2→4→6 controller.

The distinct research path implements that controller in tal/v10_policy.py,
inherited by tal/v11_policy.py. It first completes two ply, then can extend to
four for close priors, wide reply coverage, forcing moves, quiet pressure,
material imbalance or volatile native values. It can extend to six for sharp
triggers, value drift >=.10 or changed continuation preference. Incomplete
horizons are discarded; board/time ceilings still apply. Search uses the
existing neural WDL head. It is not entangled with Stockfish.

That research path supports bullet, blitz, rapid and classical. Its Bullet
profile is one neural root board (normally depth0), not two ply. It already
has no Stockfish filter. It was left unchanged in this patch. The earlier
11.0.3 tactical change remains a separately documented historical change;
this patch does not retroactively label it filter removal.

## Deliberately not shipped

No second depth controller, per-mode retuning, fabricated human target rates,
intentional blunders, new timing model, detector/style knobs or safety layer
was added. Existing config style remains tal_learned; there is no claimed CST
implementation. The brief's missing mode/controller connection was not
invented or silently transplanted between different models.

Requested hanging/fork/pin/skewer/discovery/mate/king-line/pressure/passed-pawn
scorers are not newly wired. In particular there is no naive hanging-piece
or fork bonus that could mistake pinned/overloaded/x-ray defenders for safe
captures. No --debug-tactics flag is claimed. Existing v11 legal mating proofs
and their regression tests remain separate. A complete new tactics/style
implementation and empirical human-band calibration remain unimplemented.
This patch establishes engine removal, not all requested strength features,
new Elo gains or detection evasion.

## Verification

Run with the repository's existing dependencies:

```bash
python -m unittest tests.test_tal_engine_free tests.test_v11_evidence -v
```

Five tests passed. No model was loaded or re-verified. Check Hikaru byte identity
against the parent commit when applying: git diff HEAD^ HEAD -- config-hikaru.yml
book-hikaru.json must be empty. Config/books for Hikaru are not touched.

## Highest-leverage next experiments

1. Measure the engine-free Tal baseline in complete paired clocked games;
   engine removal can reduce strength, and an improvement must be measured.
2. Choose one canonical Tal runtime and extend its existing neural-value search
   rather than connecting two incompatible controllers. Then test one bounded
   attack-compensation heuristic on development data before any held-out test.
