# Neural training outcome

The original training run completed successfully. Its artifact was created at
**11:35 a.m. CET on December 10, 2026**. It completed both epochs and 2,000
optimizer steps; its measured training-loop duration was 5,081 seconds
(84 minutes 41 seconds), including validation inside the loop. It did not
stop on the 7,200-second budget. Setup and initial evaluation are additional.

The run fitted 114,688 adapter parameters using 12,000 Tal positions from
1,334 games. Development selection used 300 positions from 34 games. Every
sample used classical input context; this was not mode-specific training.

| Development measurement | Frozen foundation | Final trained state |
|---|---:|---:|
| Exact Tal moves | 173/300 | 170/300 |
| Exact three-decision sequences | 42/232 | 40/232 |
| Exact five-decision sequences | 10/165 | 9/165 |
| Move NLL, lower is better | 1.175898 | 1.168245 |

NLL changed by -0.007653, with a game-bootstrap 95% interval of
[-0.021907, +0.006599]. The interval spans zero. Exact moves and sustained
sequences worsened. **None of the six intermediate snapshots or final state
passed the predeclared selection gate.**

Consequently, selected_step is zero, no candidate.pt was exported, and no new
weights were deployed. There is no eligible trained adapter to send to the
frozen independent 180-position / 30-game qualification. That suite remains
unused. No new training run was launched automatically.

`report.json` is the unmodified training report. `artifact.zip` preserves the
original downloaded artifact, including neural-v1/manifest.json and report.json.
`provenance.json` records its verified GitHub digest and internal file hashes.
The source is e61d436ffb60913fcd1f3af31e3cf62ede6c4e13, not the later tactical
guard fixes. No later code change is included in this training result.

[Original run](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48506631908)
