# Tal v11 measured status

**evidence collection incomplete. No live promotion.**

The first candidate changes search and model input context; its foundation weights remain frozen.
A separate neural adaptation experiment is reported independently.
Later tactical-proof and conditional-reply client changes are documented in README.md; these frozen scores do not evaluate them.

| Sample | Policy | Tal matches | Move NLL | Exact 3-decision sequences | Exact 5-decision sequences |
|---|---|---:|---:|---:|---:|
| development | v10 | 39/60 | 1.10908 | 9/39 | 2/19 |
| development | v11 | 39/60 | 1.12232 | 8/39 | 2/19 |
| development | v11_classical_input | 40/60 | 1.10053 | 10/39 | 2/19 |
| qualification | v10 | 37/60 | 1.08982 | 9/40 | 2/20 |
| qualification | v11 | 36/60 | 1.11767 | 9/40 | 2/20 |
| qualification | v11_classical_input | 36/60 | 1.09061 | 9/40 | 2/20 |

## Qualification gates

- v11: NLL improvement below .005; fewer historical moves matched; middle match regression beyond 2 pp; game-bootstrap NLL interval does not establish an improvement.
- v11_classical_input: NLL improvement below .005; fewer historical moves matched; middle match regression beyond 2 pp; game-bootstrap NLL interval does not establish an improvement.

## Autonomous games

| Mode | Wins | Draws | Losses | Unfinished |
|---|---:|---:|---:|---:|
| bullet | 0 | 1 | 0 | 3 |
| blitz | 1 | 1 | 1 | 1 |
| rapid | 1 | 2 | 0 | 1 |
| classical | 0 | 0 | 0 | 0 |

Unfinished games remain unadjudicated. These unrated games establish no platform/FIDE Elo.


## Separate native context ablation

| Event category | Games | Positions | Classical matches | Mode matches |
|---|---:|---:|---:|---:|
| blitz | 8 | 48 | 28 | 31 |
| rapid | 1 | 6 | 5 | 5 |

Small held-out native-context pilot, not mode-specific neural training or a release. Rapid has one game; population uncertainty cannot be estimated. See mode-holdout-v1/REPORT.md.


## Parent-enforced clock games

| Mode | Mode context color | Clock | Result | Termination |
|---|---|---|---|---|
| blitz | Black | 180+2 | 1-0 | CHECKMATE |
| blitz | White | 180+2 | 0-1 | CHECKMATE |
| bullet | Black | 60+0 | 1/2-1/2 | FIVEFOLD_REPETITION |
| bullet | White | 60+0 | 1-0 | CHECKMATE |

Current search, selected-mode versus classical input, no learned adapter. Startup excluded; clocks include local inference and IPC. Caps remain unfinished; these pairs establish no Elo.


## Separate v11 versus v10 clocked pilot

| Mode | Wins | Draws | Losses | Pending / unfinished | Relative performance Elo | Gain established on suite |
|---|---:|---:|---:|---:|---|---|
| bullet | 3 | 8 | 5 | 0 | -43.66 | False |
| rapid | 0 | 1 | 0 | 3 | None | False |

Offsets are relative to frozen v10 under the fixed opening/clock protocol, not calibrated website ratings. Pair-level uncertainty can be very wide. No learned adapter is used. See CLAIM-STATUS.md.


## Neural adaptation

12000 training positions; 300 development positions; selected step 0.

Training completed 2000 steps in 5081 seconds; budget stop: False.

| Development metric | Frozen foundation | Final trained state |
|---|---:|---:|
| Tal move matches | 173/300 | 170/300 |
| Exact 3-decision sequences | 42/232 | 40/232 |
| Exact 5-decision sequences | 10/165 | 9/165 |
| Move NLL (lower is better) | 1.175898 | 1.168245 |

No snapshot passed the predeclared selection gate. No candidate checkpoint was exported or deployed. The frozen independent neural qualification remains unused. A small NLL improvement does not compensate for fewer exact moves and sequences.


## Reference and limits

The Insights reference covers 69,039 Tal moves from 1,927 completed training games. Clock and TimeControl fields are absent. A later Event-header audit identifies historical Blitz/Rapid categories; see event-mode-reference.md for separate training-cohort profiles and their limits. No exact timing or Bullet profile is inferred.
A new 180-position/30-game neural qualification suite is frozen in neural-qualification-v1/manifest.json. It has not yet evaluated the learned checkpoint; see qualify_neural.py.
Game-level confidence intervals and prior research/pretraining exposure limitations remain in the JSON reports.
Evidence shard ordering and exact hashes are recorded in INDEX.json. No undetectability claim is supported.
