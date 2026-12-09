# Tal v7.2 offline experimental candidate

Base: v7.1 preview, frozen DSC-150M. No model weight, live API or deployment changes.

The v7.1 matched arena had 12/12 identical full trajectories to fixed two-ply. This does not distinguish an inactive gate from activated-but-ineffective reasoning. v7.2 tests both.

- Extend for broad reply uncertainty, close candidates, tactical forcing, quiet king-ring pressure, material imbalance or volatile native WDL. Track triggers, depth and final overrides. Maximum 93 evaluated board slots per decision; up to six ply.
- Admit one additional plausible quiet pressure-building move. This is a geometric proxy, not learned strategic understanding.
- Include a tactical counterattack candidate among opponent replies, even outside the most probable native replies. Deeper opponent choices are compared by adverse native WDL. This is bounded and not exhaustive.
- Combine native WDL across horizons with a conservative worst-sampled-response component; material imbalance triggers calculation but does not award a sacrifice bonus. Six ply cannot prove long-term compensation.
- Historically weighted book sampling supports seed-controlled diversity, excluding weakly supported entries when established choices exist. Tested separately; not wired into the live API.

The workflow compares exact 12 opening/color fixtures against the pinned v7.1 artifact, same opponent and node budget. Stockfish is an offline opponent only. No human Elo or style qualification can be inferred. Synthetic regression cases are not a historical test set. Promotion requires a larger held-out paired arena and independent historical tactical/quiet/compensation tests including Tal losses, with no training/test overlap. Do not select thresholds on the held-out set. Report caps and failed tests explicitly.

No claim of strength improvement is made until completed evidence is reviewed.
