# Session memory audit

This audit describes commit 06e0820. See the [band audit](band-style.md) for
the current selector, baseline and gates.

Run the paired audit from the repository root with the Tal and Hikaru 79M
checkpoints and Stockfish 15.1. The default sample is 120 plies at 2000,
seed 714. The baseline uses the same timing and quality filter as the new
selector. Both choose on the same positions along the memory-enabled
trajectory. Books are tested separately. The normal session draw is fixed
and no result is reported between partial games.

```sh
python -m tools.verify_distribution --models /path/to/checkpoints --stockfish /usr/games/stockfish --log moves.jsonl
python -m tools.verify_distribution --replay --log docs/memory-2000.jsonl
```

A session holds style weights and its opening repertoire. The weights in the
three YAML files are engineering defaults. Checks and captures map to
aggression, other pawn moves and castling to structure, and quiet king and
rook moves to technique. Other moves are neutral. The stored tag represents
an intention, so a tactical detour can depart from it. The fifth decision
can choose a fresh plan. Recall restores the stored tag before scoring.
Forgetting removes only the node. Draw counts survive. The log's eval_cp is
the selector input, which can use Maia's WDL proxy or a Tal candidate score.
When a threefold is available the live Maia path uses the guard's root
evaluation if available. The independent 5,000-node judge supplies loss and
signed changes. See [measurement definitions](human-play.md).

The coherence gate requires at least 70% adjacent unchanged plan tags within
rolling 20-decision windows, grouped by game and mover. Move-tag stability
uses the actual moves on both sides. A stateless selector has no stored plan.
The median screen uses 0.5–1.5 times the rating anchor. Accuracy may change
by at most ten percentage points and signed change variance must remain
within 0.5–2 times baseline. These are exploratory regression tolerances.
All previous timing and rating-specific blunder gates still apply.

Replay recomputes controlled probes with the current code and configuration.
Each profile receives the same 2,000 seeded matching lookups with a conflicting
active plan. Successful reuse requires restoring the stored plan. The
target ranges are 90–95% reuse and 5–10% forgetting. A knight shuffle
compares two neutral candidates with a 0.10 policy lead for the draw at
−200 and +200 cp. This tests relative preference before stochastic sampling.
The repertoire probe counts distinct complete five-ply archive sequences in
15 games per profile and color, including recorded opponent moves.

## Results at 2000

The [raw log](memory-2000.jsonl) covers 120 plies of one game. The
[report](memory-2000.json) records 14 changed choices. Replay exits 1.
The only failing gate is the 5–11% blunder band. Neither version produced a
150 cp error on this trajectory. Two forced responses exceeded one second
including compute, though the mean passed.

| Measure | Before | With memory |
|---|---:|---:|
| Stored plan stability | No plan | 81.13% |
| Actual move-tag stability | 34.21% | 40.18% |
| Median sampled seconds | 5.32 | 5.32 |
| P95 / median | 3.19 | 3.19 |
| Log Q-Q correlation | 0.986 | 0.986 |
| Complexity-time r | 0.588 | 0.589 |
| Forced mean including compute, s | 0.722 | 0.738 |
| Blunders | 0/120 | 0/120 |
| Accuracy | 75.83% | 75.00% |
| ACPL | 20.89 | 21.03 |
| Eval-change variance, cp² | 1684.71 | 1632.44 |

The game had one matching position and reused its plan. The additional
controlled probes gave the following results. Each profile uses the same
random sequence for the forget test. The baseline has no memory or draw
penalty, so the candidate with the policy lead wins both draw comparisons.

| Probe | Before | With memory |
|---|---|---|
| Stored plan reuse | No storage | 91.55% |
| Forgotten matches | No storage | 8.45% |
| Draw preferred at −200 / +200 | Yes / yes | Yes / no |
| Tal openings, white / black | 11 / 7 | 2 / 2 |
| Hikaru openings, white / black | 11 / 13 | 2 / 2 |
