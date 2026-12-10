# Tal v11 — authentic play research

Status: **experimental; no promotion and no change to the live v10 service**.

## Direct measurement status

See [CLAIM-STATUS.md](CLAIM-STATUS.md) for what the evidence can establish.
A new clocked v11-versus-v10 Bullet pilot completed 16 games: **3 wins, 8 draws,
5 losses** for v11, point performance offset **-43.66 relative Elo**. Its
conservative opening-pair interval remains too wide to establish a clear gain
or regression. This is not a website rating. All moves, PGNs and clocks were
verified. A four-game Rapid screen is running; unknown outcomes are not draws.
The neural run completed two epochs / 2,000 steps. No snapshot passed selection:
Tal matches fell from 173/300 to 170/300, three-decision sequences 42 to 40,
and five-decision sequences 10 to 9. No checkpoint was exported or deployed;
the frozen independent qualification remains unused. See [the neural result](neural-v1/README.md).
Client source retains page-visible DOM elements; undetectability is unproven.

## Focused tactical work after the frozen experiments

Source backend **11.0.3-research** extends the existing checking-mate-in-two
proofs to Bullet and Blitz. Bullet previously skipped these proofs entirely;
its one-board neural profile had no continuation search to catch the omission.
The recorded Scandinavian loss at 40...Kb4 allows 41.Rb6+ Ka5 42.Rc5#.
The updated guard excludes that move and selects 40...Ka6, which escapes this
checking-mate-in-two class. All original node/time/root limits are unchanged.
The replay corrected this one development case 10/10 times, with a ~2.4ms
median guard time on the local CPU; this is not end-to-end move latency.
See [strength-fix-v1/README.md](strength-fix-v1/README.md) for reproduction,
frozen neural probabilities and the complete legal proof. Existing v10 live
service and the already-running match use their original source snapshots.
The old match scores do not evaluate this new change.

`tal/v11_tactics.py` adds bounded legal proofs instead of another parameter
sweep. It checks examined choices for an opponent mate in one. In all modes
it can prove a checking mate in two by verifying every legal defender response.
Only completed proofs affect selection; partial calculations make no tactical
claim. There is no material/aggression bonus or Stockfish dependency. Node and
small soft-time limits differ by mode. Book/forced/mate-in-one shortcuts remain.

The targeted defense change checks candidates in every mode for
an opponent's forced checking mate in two. Every legal defense must be refuted
before a candidate is excluded; stopped or incomplete branches do not count as
proof. This shares the existing node/time ceilings, rather than adding another
search budget. Immediate-mate checks have priority in every mode. When no
tactic is proven, the native Tal-policy preferences remain unchanged. This is
code-level tactical reasoning, not evidence of exact Tal cognition or higher Elo.

`tactical-failure-diagnosis.json` examines the final decisions in the old clocked
Blitz pair. Both games were losses for mode context. In the Black game there
were three legal alternatives not refuted by immediate mate; in the White game,
all last-turn alternatives allowed mate in one. A local tactical guard targets
the first failure pattern, but cannot undo an already lost position. These
checks do not establish an Elo gain or replayed wins; the frozen games did not
use the new guard. No new strength benchmark was started for it.

The v11 client now supports the user's requested **conditional instant-reply
suggestions**, not automatic move execution. See [the client notes](../../extensions/TAL-V11.md).
The client and research backend are separate versions; no failed candidate was
silently deployed. No extension concealment or undetectability is asserted.
Baseline: `36b602851acc86b8caed047578d900c9366838e2` on `tal-v10`.

The first search candidate **failed qualification**: v10 matched 37/60 Tal
decisions, full v11 36/60, and classical-input v11 36/60. Neither candidate
improved held-out NLL. It remains a failed research control, not a release.
See [REPORT.md](REPORT.md) for paired evidence and ongoing standalone/neural
results. The separate sequence-trained adapter has not yet been qualified.

After the frozen experiment began, a separate runtime fix split model batches
into 1/2/4/8 positions for Bullet/Blitz/Rapid/Classical, checking the soft deadline
between calls and retaining only complete search horizons. The older Blitz
measurement (~3.23s depth2 p95) does not measure this fix. It is unit-tested but
has not earned a latency or playing-strength claim from a new full benchmark.
Repeated automatic check-ins are paused to conserve the user's usage; the
existing bounded jobs continue without starting another research sweep.

## Insights-style failure diagnosis

The next direct measurement is now available in
[mode-holdout-v1/REPORT.md](mode-holdout-v1/REPORT.md): eight adaptation-disjoint
Blitz games, six consecutive decisions each. Native Blitz conditioning matched
31/48 moves versus 28/48 with classical context, with better NLL and 3/5-decision
agreement. This is a small context-ablation pilot, not mode-specific training or
an Elo claim. Only one Rapid game remained, so its uncertainty is not estimable.
Two Bullet games also completed under parent-enforced 60+0 clocks; a bounded
Blitz 180+2 pair is running. Existing neural training still uses classical inputs.

[style-diagnostics.md](style-diagnostics.md) compares v10/v11 with Tal on the
same development positions, by phase and piece, with game-level uncertainty in
the accompanying JSON. It measures quiet preparation, checks, captures, material
exposure and follow-up/reversal patterns, rather than trying to increase every
raw count. No proprietary accuracy formula or synthetic timing profile is used.

The scored-root coverage check identifies whether a missed Tal move was even
examined by the continuation search. This separates weaknesses in the prior/
candidate proposal from errors evaluating a retained plan. The diagnostic does
not tune on qualification results or claim that widening the pool alone fixes
authenticity. A regression test verifies that post-book decisions do not change
with the repertoire seed: these moves are selected deterministically, not sampled
randomly from candidates. Historical opening variation remains separate.

The first candidate fixes time-control conditioning, explores plausible own
continuations rather than a single greedy rollout, and correctly values optional
draw claims. It preserves full causal history, instant historical book/forced/
mate moves, bounded neural evaluation and deterministic post-book selection.
The first search candidate's neural weights are frozen. A separate bounded
neural experiment trains low-rank adapters on consecutive Tal decisions; it is
not enabled by default and has not earned promotion. Repertoire variation follows actual Tal game counts;
there are no random bad-move, artificial-delay or sacrifice bonuses.

Read [PROTOCOL.md](PROTOCOL.md) for hypotheses, exclusions, promotion gates and
known limits. `tal/v11_api.py` and `Dockerfile.v11` provide the compatible research
service; their presence does not mean the candidate is deployed.

## Insights reference

`insights-reference.json` records actual counts, denominators and game-level
bootstrap intervals from **1,927 unique completed training games / 69,039 own
moves**, including wins, draws and losses. It reports piece activity, checks,
captures, quiet moves, king pressure, material exposure and repeat maneuvers by
phase, color, result and career period. These are measurements, not quotas for
move selection. Each game's historical result remains distinct from move quality.

| Phase | Tal moves | Quiet | Checks | Captures |
|---|---:|---:|---:|---:|
| Opening | 23,064 | 84.68% | 0.98% | 14.87% |
| Middlegame | 31,984 | 69.12% | 5.54% | 27.54% |
| Endgame | 13,991 | 73.31% | 11.59% | 16.68% |

Capture and check categories can overlap. A "geometric material offer" simply
means the moved piece can legally be captured and its value exceeds captured
material; it includes ordinary defended-piece exposure and is **not a verified
sacrifice rate**. The report does not pretend otherwise.

All **2,431 raw PGNs lack TimeControl headers and clock annotations**. Authentic
Tal bullet/blitz/rapid timing profiles cannot be inferred from this archive.
No CAPS/ACPL/accuracy statistic is fabricated. Official Insights/Advanced Stats
documentation is linked in the protocol, including the limits of accuracy as a
player-strength indicator.

A later header audit found **60 explicitly event-labeled Blitz games and 11
Rapid games** despite the missing clock fields. See
[event-mode-reference.md](event-mode-reference.md) for separate, deduplicated
training-cohort profiles and uncertainty. These historical event categories
support mode-specific style references, but do not supply exact clocks, modern
platform ratings or a Bullet reference. This evidence was found after the
current neural run began; its classical input assumption remains documented.

## Frozen experiment

`experiment-v1/manifest.json` freezes 120 decisions from 20 games: 60 development
and 60 qualification. Each role has five games per color and six consecutive own
decisions per game, after ply 30. All train opening prefixes, prior v10 behavior
games, and cross-role opening prefixes are excluded. Earlier research and model
pretraining exposure remain unknown; this is not certified pristine holdout data.

The root-mode check confirms that the neural inputs differ by selected mode.
Historical time controls are missing, so its numbers are diagnostic rather than
proof of authentic Tal-per-mode performance:

| Native context | Exact historical moves / 60 | Move NLL |
|---|---:|---:|
| Bullet | 40 | 1.11216 |
| Blitz | 37 | 1.15842 |
| Rapid | 40 | 1.11804 |
| Classical | 39 | 1.09076 |

The bounded research workflow runs paired historical controls and **16 autonomous
v10/v11 games**: two opening families, both colors, all four modes. Games have a
100-ply cap; unfinished games remain unadjudicated. It uploads raw records and
PGNs even after failure. The original modes' real wallclock budgets apply in the
arena; historical ablations use equal 93-board ceilings and memoized predictions
for reproducibility. Memoized timing is not a production latency claim.

## Separate neural experiment

Before seeing a trained checkpoint, `neural-qualification-v1/manifest.json`
freezes **180 decisions from 30 new games**, 15 games per color, six contiguous
own decisions per game. Previously evaluated v10/v11 games, all train opening
prefixes, fitted exact positions and repeated qualification opening prefixes
are excluded. Its SHA256 is
`d701ee7e28f033c9e2bbe06a80fca7864a6fd5d01a6ad6ca4663bc12076b2c60`.
`qualify_neural.py` checks the actual training manifest against the frozen
training fingerprint before it loads an adapter, then compares untouched base
and adapted policies on the same histories. It records game-bootstrap
uncertainty and the historical gate; it never automatically promotes a model.
This test has been frozen, **not yet evaluated**. No second training run was
started. Earlier research and upstream pretraining exposure remain unknown.

`train_neural.py` trains rank-4 adapters in the last two transformer blocks and
the policy query/key projections, on up to 12,000 post-opening Tal decisions.
It groups intact consecutive three-own-decision sequences, penalizes the weakest
decision in each sequence, and anchors policy and WDL outputs to the unchanged
foundation. Future moves are training labels only, never inference inputs. The
training partition includes draws and losses, not only spectacular wins.

The budget is at most two epochs / two training hours, with at most 300
development validation positions after game/opening/exact-position exclusions.
Validation records actual sample size when exclusions reduce it. A checkpoint
is retained only if its NLL improves by .005 or more, exact matching and 3/5-move
sequence counts do not fall, and no phase loses more than 2 percentage points.
This is a development screen; even a retained checkpoint still needs independent
qualification and autonomous strength/tactical tests. It is not loaded by the
API automatically. `tal/v11_adapter.py` supplies the explicit research loader.

Reproduce after installing the pinned dependencies in the workflow:

```bash
python -m research.v11.insights --archive /path/Tal.zip --output /tmp/insights.json
python -m research.v11.benchmark --archive /path/Tal.zip --checkpoint /path/dsc-150m-v1.safetensors --output research/v11/experiment-v1 --stage development
python -m research.v11.benchmark --archive /path/Tal.zip --checkpoint /path/dsc-150m-v1.safetensors --output research/v11/experiment-v1 --stage qualification
python -m research.v11.arena --checkpoint /path/dsc-150m-v1.safetensors --output research/v11/arena-v1 --mode rapid
```

No platform detector test has been performed. No Elo, undetectability or improved
neural-representation claim follows from these experiments.
