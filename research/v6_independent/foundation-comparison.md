# Three-way foundation comparison — preregistration

Frozen Tal Maia3-79M (exact original release), official DSC-150M v1, and
the exact DSC-150M depth-8/rank-8 Tal research adapter (artifact 16165382331).
The pinned loader follows the earlier verified DSC loader and adapter
construction; no serving code is imported or changed.

All models use their native legal probabilities, full causal history,
deterministic decoding, no book, no external style modifier and no
engine-based move selection. Native rating settings differ in semantics;
this compares usable foundations, not pure architectures at matched
parameter counts. Historical: all eligible post-ply-24 decisions in the
22 already exposed development games, with exact, NLL, top-8 and 3/5
consecutive-turn matches. Tactics: the same 388 public development cases
(56 original plus 332 additional), with all picks frozen before the
common candidate-union referee at 12K/60K nodes. Preserve bound-aware
viable/refuted/uncertain labels and hard-negative comparison. Only
aggregate outputs are published from the historical/tactical runner.

Standalone: 6 opening families x both colors x 3 opponent budgets
(600/2400/9600) x 3 models = 108 planned isolated trajectories. All
share starts, opponent binary, cap and deterministic settings; no
opening book for any arm. Use the independent replay and pairing
framework, record capped games as unresolved, not draws. Report
opening-cluster score intervals and game-cluster historical intervals.

Selection rule: no new model training or retuning on this panel.
Identify a provisional foundation only if it preserves historical
likelihood/exact/sequence resemblance while reducing adjudicated
tactical errors and improving standalone scores across budgets.
Conflicting metrics or wide intervals mean no definitive winner.
Long-term compensation remains underpowered. Require fresh sealed
qualification before any final promotion. Previously exposed games
are not an independent test; no original reserve or qualification
data is opened, no model weights, live API or deployment changed.

## First run 48366995454
All 108 standalone trajectories verified (106 terminated, 2 capped).
600 nodes: Maia 7/2/3/0, DSC 4/6/2/0, adapted DSC 3/3/5/1.
2400 nodes: Maia 2/5/5/0, DSC 2/5/5/0, adapted DSC 0/4/7/1.
9600 nodes: Maia 0/0/12/0, DSC 0/2/10/0, adapted DSC 1/0/11/0.
Entries W/D/L/cap. No winner, no calibrated Elo. Historical panel prepared
720 positions (388 tactical cases) but failed the legal-probability gate
in Maia scoring after 200 rows. Repair historical-only scoring to use the
same native unbooked Maia distribution rather than its practice wrapper,
which returns no moves on optional draw claims; preserve legality checks
and add diagnostic details. Do not rerun the already completed arena.
The newer 701-case Work development expansion includes known training
exposure and Maia-conditioned hard negatives: useful for future development,
not an unbiased cross-architecture qualification cohort.
