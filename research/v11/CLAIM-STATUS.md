# Evidence required for the requested claims

## Elo gain

`relative_strength.py` starts a version-versus-version comparison with **v10 as
the opponent**, rather than relabeling the earlier mode-context games as an Elo
comparison. Colors and eight opening families are paired; clocks are enforced
by the parent process. Both sides use the same verified frozen foundation.
No Stockfish or trained adapter participates in this first pilot.

The initial bounded runs are 16 Bullet games (8 pairs, 150-second per-game
safety cap) and a 4-game Rapid screening (2 pairs, 480-second per-game cap).
The Rapid screen is too small to establish a gain by itself. Caps, errors and
pending games retain unknown-outcome bounds. No unfinished game is silently
discarded or assigned a draw. Opening pairs, not individual moves, are the
uncertainty units. The conservative score bound and its assumptions are written
in each report; positive point estimates alone do not pass its gain criterion.

Any Elo offset is **relative performance against frozen v10 under this exact
arena protocol**, not an absolute account rating. Existing legacy Stockfish
anchor calibration is not reused: it was not calibrated to human/site Elo and
the user requested no Stockfish. Small fixed-suite results cannot establish
top-10 strength.

The Bullet pilot completed all 16 games: **3 wins, 8 draws, 5 losses** for v11.
Its point performance offset is **-43.66 relative Elo**, with a conservative
pair-level interval spanning negative and positive differences. This does not
establish a gain or a definite regression, and is not an absolute account rating.
Every game and its clock deductions were replay-verified. Rapid remains pending.

Clocks start after the fixed opening prefixes, equally for both versions.
The recorded pilot is now development evidence for `strength-fix-v1`: a later
Bullet/Blitz tactical change was diagnosed from a loss in these games. The
published scores describe the earlier frozen candidate only. Replaying a fixed
mistake does not qualify the new version or establish a new Elo gain. Fresh
evaluation would be needed for that. No extra training was started.

## Tal fidelity

The first neural run completed two epochs / 2,000 steps and failed its
development selection gate: exact moves 173 to 170, exact three-decision
sequences 42 to 40, five-decision sequences 10 to 9. None of the snapshots
qualified; no checkpoint was exported or deployed. The lower final NLL did
not establish an improvement with its game-bootstrap interval.

The 180-position / 30-game neural qualification remains frozen and unused. It
would compare a future eligible retained checkpoint with its untouched
foundation on identical causal histories, move likelihood and exact 3/5-decision
sequences. It is separate from the clocked strength match. Eight game-disjoint
Blitz games previously supported a native context-conditioning pilot, not a
mode-trained model or exact Tal cognition.

Finite historical agreement can be measured. Exact replication of Tal across
all positions and contexts cannot be established from those samples.

## Undetectability

`claim-evidence.json` records a source audit. The current client creates
page-visible `.mg-notch` DOM elements. Same-page scripts can query those nodes.
A `window` disposal hook is also declared; execution-world isolation varies by
userscript manager. These observations **do not show whether Chess.com checks
or flags them**, but they prevent treating the client as proven unobservable.

The private platform detector was not accessed or tested. Tal-like decisions,
check/capture rates, or a historical-agreement score do not establish detector
evasion. No concealment change, live-account test or undetectability guarantee
has been introduced.

The hourly automated check-ins remain paused. These are bounded, explicitly
requested measurements, not another parameter sweep or repeated training run.
