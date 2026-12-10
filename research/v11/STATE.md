# Autonomous work checkpoint

User request: continue independently as Tal v11 while the user sleeps. Improve
authentic Mikhail Tal reasoning, strategy, strength and time-control behavior;
avoid arbitrary random moves and Stockfish move selection. Also use public
Chess Insights/Advanced Stats categories and actual Tal statistics as references.
No numerical undetectability claim is supported or promised.

## Current durable state

- Latest collected neural result: run 48506631908 / job149014080460 completed
  successfully, artifact16395825211 created 2026-12-10T10:35:32Z (11:35 CET).
  Two full epochs / 2,000 steps / 5,081 seconds in the training loop; not a
  time-budget stop. 12,000 train positions from1,334 games; validation300/34.
  No snapshot passed selection; final exact173->170, three-decision42->40,
  five-decision10->9, NLL1.175898->1.168245 with difference CI crossing zero.
  selected_step=0, no candidate.pt exported, no deployment, no neural holdout
  consumed. The original verified artifact, report and provenance are committed
  in neural-v1/. No replacement training or automatic polling was started.
  Older pending statements below are historical checkpoints, not current state.

- Repository `p4stuckonrepeat/maia-bot`, branch `tal-v11`.
- Frozen baseline branch `tal-v10`, commit
  `36b602851acc86b8caed047578d900c9366838e2`.
- Candidate code: `tal/v11_policy.py`, `tal/v11_api.py`, `tal/v11_adapter.py`.
- Reference: `research/v11/insights-reference.json`, reproducible by `insights.py`.
- Predeclared experiments and gates: `PROTOCOL.md`, `RUN.json`.
- Frozen fixture SHA256:
  `29754cabef829ddc1220095443b4d95021d4ebf45c36ef4ed922590f78ae9c7b`.
- Research trigger: a push changing `research/v11/RUN.json`; it launches
  `.github/workflows/tal-v11-research.yml`. Other pushes do not restart research.
- Research is bounded: at most two concurrent jobs; six jobs, 175-minute ceiling
  each. Neural training has its own 7,200-second training cap.
- Results are uploaded as `tal-v11-historical`, `tal-v11-bullet`, `tal-v11-blitz`,
  `tal-v11-rapid`, `tal-v11-classical`, `tal-v11-neural` GitHub Actions artifacts.
- Live v10 was not replaced. The v11 API files are compatible research code,
  not proof that v11 is online.
- Source publication commit: `54a4cfe15eaac0c9b84cd2ecb6f95592fdce9e8f`.
  Regression run `48505791551` passed all 61 tests. Research run
  `48505791759` started after the usage interruption was resolved; it did not
  run overnight during that interruption.
- That first research run failed during the PGN download: the source returned
  HTTP 465 to GitHub runners. Execution attempt 2 uses the exact checksum-pinned
  `research/v11/assets/Tal.zip` snapshot. No policy or dataset selection changed.
- Replacement research run: `48506631908`, source commit
  `e61d436ffb60913fcd1f3af31e3cf62ede6c4e13`. Regression run `48506631916`
  passed all 64 tests. Bullet completed successfully; historical and Blitz jobs
  were active, with Rapid/Classical/neural queued at the last inspection.
- Local development finished: v10 39/60, mode-conditioned v11 39/60 with NLL
  regression +.01324, classical-input v11 40/60 with NLL improvement -.00855
  and game-bootstrap interval [-.02053,+.00394]. No established gain/promotion.
- Local real neural smoke completed one gradient step on 12 train / 99
  validation positions. This verifies the training pipeline, not improvement.
- Local qualification completed: v10 37/60, full v11 36/60, classical-input
  v11 36/60. NLL changes were +.02785 and +.00079 respectively. Both fail the
  historical promotion gate. Keep this failed candidate as a control; do not
  tune it using these qualification labels.
- Four full-cap Bullet games and their PGNs were downloaded from the replacement
  run's `tal-v11-bullet` artifact and replay-verified: one draw, three unfinished
  at 100 plies. Native v11 Bullet median was ~96 ms on the runner; book median
  ~.44 ms. These are isolated-run compute times, not end-to-end phone latency.
- The user subsequently prioritized minimizing usage and avoiding a ten-hour
  research session. The six hourly follow-ups are now PAUSED. An attempted
  one-shot reschedule failed and was verified not saved. Do not silently resume
  polling, create repeated tasks, or launch new sweeps. Existing bounded GitHub
  jobs continue independently; collect their results on the next requested pass.
- Blitz's four games completed: one win, one draw, one loss, one capped game.
  The measured original candidate used large batches and could exceed its 2.5s
  soft budget (~3.23s p95 at depth2). A later runtime fix splits model batches
  by mode (1/2/4/8), checks the deadline between chunks and discards incomplete
  horizons. This is NOT included in the already-running immutable experiment;
  do not relabel old timings as evidence for the fix or start a full rerun.

## Next autonomous iteration

Latest source is 11.0.3-research. A separate local worktree,
`/workspace/scratch/b5416dc49872/maia-bot-v11-strength`, keeps the running Rapid
pilot's original code intact in `maia-bot-v11`. Bullet and Blitz now use the
remaining existing tactical allowance for checking mate-in-two proofs, both
defensive and attacking. No budget/profile/weight increase was made.
`strength-fix-v1/fixture.json` stores the original neural probabilities and full
history for the Scandinavian Bullet loss at ply79. A complete legal proof
refutes 40...Kb4; the new guard selects 40...Ka6 in 10/10 focused replays.
`replay_strength_fix.py` reproduces this without another neural run or match.
All 94 Python regressions passed, including three new tactical tests. This is
post-hoc development evidence; do not score it as a new win or Elo gain, and
do not tune on the untouched neural qualification suite. The source change is
not live. The original match must finish with its frozen source; collect/report
from that original checkout or its manifest-bound commit, without pooling
the new guard into the old results. Neural training was still in progress at
the latest check; no new run or hourly automation was started.

User explicitly requested establishing gains, overriding the earlier request
to avoid unnecessary benchmarks for these necessary measurements. A bounded
latest-v11 versus frozen-v10 clocked pilot is now running, not a parameter sweep:
16 Bullet games / 8 paired opening families (150s safety cap/game) and four
Rapid games / 2 pairs (480s cap/game). Local logs are
`/workspace/scratch/b5416dc49872/tal11-relative-bullet.log` and
`/workspace/scratch/b5416dc49872/tal11-relative-rapid.log`; outputs are under
relative-strength-v1/. Do not start duplicates. Immutable mode manifests bind
model, policy and clock-arena source hashes; changing those files prevents resume.
Use the same CLI with --report-only after completion to generate current JSON
and Markdown summaries. Point offsets are only relative to v10; unfinished
games stay unknown and confidence uses opening-pair units. See CLAIM-STATUS.md
and claim-evidence.json for explicit strength/fidelity/detection claim scope.
The neural checkpoint is still pending; its frozen qualification is not consumed.
Hourly automations remain paused to conserve usage.

Bullet version pilot has now completed: 3 v11 wins, 8 draws, 5 losses, all 16
games completed. Point performance offset is -43.66 relative Elo versus v10;
the conservative pair interval is extremely wide and does not establish a
gain or definite regression. All Bullet PGNs and clock deductions were verified.
Rapid screening is still running; do not score pending/capped games as draws.
The source audit confirms page-visible client DOM. This does not show whether
the platform detects/flags it, but undetectability is not established.

Latest user direction: stop unnecessary benchmark sweeps; prioritize concrete
tactical reasoning without Stockfish and sensible Bullet replies. The user
explicitly selected **show conditional instant replies**, not automatic moves.
New v11 client/build script and extensions/TAL-V11.md implement that choice.
The backend adds bounded mate-in-one refutations and checking mate-in-two
proofs, with tests. These changes postdate all frozen experiments and have no
new Elo/authenticity benchmark claim. The old clocked Blitz pair finished with
two mode-context losses. The last-move diagnosis found three non-mate1-refuted
alternatives in the Black game, none in the White game; see the diagnosis JSON.
Keep the new guard/client work separate from old results and unreleased weights.

Further focused strength work adds opponent forced checking mate-in-two
refutations in Rapid/Classical under the SAME proof node/time ceilings. The
proof records all defender branches, rejects draw escapes, and never uses an
unfinished result. Bullet keeps its cheaper immediate check. New tests verify
the entire mating tree, budget interruption and unchanged native probabilities
when no proof exists. Backend API source is 11.0.2-research, not a live release.
No additional benchmark sweep, training run, concealment mechanism or detector
claim was introduced. The trained checkpoint still requires its existing gates.

Latest direct mode measurement: see mode-holdout-v1/REPORT.md. Native Blitz
conditioning matched 31/48 versus classical 28/48 across eight adaptation-disjoint
games and improved NLL/3/5-decision agreement. One Rapid game is inadequate for
population inference; its CI is suppressed. No learned adapter was used.
Parent-enforced clock arena: clock-ablation-v1/bullet-*.json/pgn contains two
completed 60+0 games, mode context scoring a win as White and draw as Black.
A single bounded 180+2 Blitz pair was started locally, log
`/workspace/scratch/b5416dc49872/tal11-clock-blitz.log`, max 450 seconds/game.
The first Blitz clock game completed: mode context as White lost by checkmate
at 150 plies. Its PGN and clock deductions were verified; the reverse game is
still running. Collect its files later; do not launch duplicates or new training.
These are complete-game context ablations, not Elo or strategy proof.

New mode evidence: PGN Event labels explicitly identify 60 raw Blitz games and
11 Rapid games. `event_mode_reference.py` extracts descriptive original-training
cohorts only; see event-mode-reference.md/json for counts and phase/piece profiles.
Clock and TimeControl fields remain absent. No genuine Bullet reference exists
in these labels. Do not equate event categories with exact modern time controls.
The current immutable training run already assumes classical input even for
these games; keep that limitation visible rather than relabeling its results.

The neural qualification suite is now frozen at
`neural-qualification-v1/manifest.json`: 180 positions, 30 games, 15 per color,
six consecutive own decisions each; SHA256
`d701ee7e28f033c9e2bbe06a80fca7864a6fd5d01a6ad6ca4663bc12076b2c60`.
Use `python -m research.v11.qualify_neural --stage evaluate --checkpoint ...
--adapter ... --training-manifest ...` after the existing training run finishes
and exports an eligible candidate. The script checks training data identity
and the frozen exclusions before inference. No new training or evaluation was
launched when freezing this suite. Root qualification is only one gate;
autonomous/tactical validation remains required for promotion.

The paired Insights-style development diagnosis is in style-diagnostics.md/json.
Run `python -m research.v11.style_diagnostics` to reproduce from raw development
evidence or its committed shards. It compares identical positions by phase and
piece, with clustered uncertainty. Five of 21 full-v11 misses with completed
scores had Tal's actual move outside scored roots; the other 16 were evaluated
but not selected. This is diagnostic evidence, not grounds to tune on the
qualification set or add unconditional aggression bonuses. A seed-invariance
test verifies deterministic post-book selection. Existing queued neural training
remains the only new training experiment; no extra broad sweep was launched.

1. Inspect Actions runs for `tal-v11`. If a research run is active, inspect
   progress and fix only concrete failures; do not launch overlapping training.
2. Download artifacts after completion and preserve reports, replayable PGNs,
   manifests and raw decision evidence in this branch. Split oversized JSONL
   evidence into modest shards; publish an index of exact hashes.
   `python -m research.v11.finish` verifies and shards collected evidence and
   generates REPORT.md, summary.json and INDEX.json. Raw files must be placed
   under experiment-v1/, arena-v1/ and neural-v1/ as uploaded by the workflow.
3. Compare paired historical and autonomous results honestly. Do not select or
   tune using qualification labels. A failed gate means an unqualified candidate.
4. If the neural experiment retains `candidate.pt`, verify the parameters and
   archive/model identities using `tal/v11_adapter.py`, then evaluate a fresh
   frozen qualification suite and tactical negative examples before any live
   integration. Do not turn the development screen into a promotion claim.
5. If it fails, inspect development-only failures, form one bounded new
   hypothesis, and freeze a new qualification manifest before evaluating it.
   Preserve failed experiments; do not keep trying variants on the same holdout.
6. Measure mode-specific latency separately, keeping instant historical book,
   forced moves and mate-in-one paths. No artificial thinking delays or blunders.
7. Publish the outcome and a concise final report. Stop repeated work when the
   bounded experiments are complete and results are documented, or when a
   genuine blocker requires information unavailable in the connected sources.

## Environment/reproduction

Local worktree `/workspace/scratch/b5416dc49872/maia-bot-v11`; venv
`/workspace/scratch/b5416dc49872/tal10-venv`; assets
`/workspace/scratch/b5416dc49872/tal10-assets`. These scratch paths may not survive;
the pinned workflow can reconstruct the environment and verifies model and
archive digests. Source and reports belong in Git, not an extra repository copy.
Git push over unauthenticated HTTPS is unavailable in this environment; the
connected GitHub Git-data tools can publish blobs/trees/commits and update the
branch with an expected-head lease. Never publish private configured API keys.

The Tal archive has no clock or TimeControl fields; some Event names explicitly
label Blitz/Rapid categories, now extracted above. The frozen DSC model is
conditioned on time control; that alone does not establish historical per-mode
authenticity. All prior-research/pretraining overlap limitations remain explicit.
