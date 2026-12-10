# Tal v12 policy candidate: prove the attack, preserve the preference

Commit message: Add bounded checking-move proof repair without changing Tal's ordinary preferences.

This is an experimental, opt-in `Tal12` selector. The live v11 API and extension
remain unchanged. No model weights, books, Hikaru files or Lichess runtime files
were changed. No external chess engine is used.

## Decision rule

Run the complete existing v11 policy first. In non-Bullet modes, if that policy
has not already proved a win and its existing deadline has at least 2 ms left,
check up to six legal checking moves whose current policy probability is at
least 2% of the highest probability. The extra proof traversal has a ceiling of 384
nodes and 15 ms, further limited by the existing remaining deadline. These are
work limits, not added think-time targets or a new depth controller.

Override the policy only for a completed mate-in-one/two proof. Every legal
defender reply must allow mate; a claimable draw defeats the proof. Incomplete
proofs never affect a move. If several wins are proved, retain the highest
existing policy preference. Otherwise the entire probability vector is copied
unchanged. No attack bonus, sacrifice penalty, material evaluation, new sampling
or neural call is introduced. Existing book shortcuts remain outside this path.
Bullet bypasses this repair entirely.

This narrow invariant protects the existing preferences; it does not establish
that the underlying frozen model already reproduces Tal's whole playing style.

## Measured evidence

| Rapid development measure | v11 | v12 candidate |
|---|---:|---:|
| Actual historical moves matched | 40/60 | 40/60 |
| Negative log likelihood | 1.10661144 | 1.10661144 |
| Exact three-decision sequences | 10/39 | 10/39 |
| Exact five-decision sequences | 2/19 | 2/19 |
| Changed selected moves | — | 0/60 |

These are 60 development positions from ten games. No new qualification labels
were consumed. Bootstrap intervals of zero for these identical paired outputs
are sample descriptions, not evidence that population style loss is impossible.

The initial six-position training mating screen found no additional proofs.
A separate, expanded screen scanned 768 training-bucket Tal wins and 1,091
historical checking roots in the final 20 plies. It found 21 positions with a
legally verified checking mate-in-two. The candidate added one completed proof
and changed one selection. These screens overlap: do not sum them as 27 unique
positions. The expanded screen is selected for mating opportunities and tests
native priors plus proof layers, not full search or unbiased tactical accuracy.

The one changed position was then rerun through complete v11 Rapid search:

```text
FEN: 1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30
v11: Rh7 (2 ply; 13 evaluated boards; 2.418 seconds on this runner)
v12 repair: Rh8+ (the historical move)
All legal defenses:
  ...Bxh8  Nh7#
  ...Qg8   Qf7#
```

Every saved proof tree in the expanded screen was independently replayed to
check legal-defense coverage and actual terminal checkmate. Across that screen,
extra repair latency was 0.358–3.853 ms, median 0.773 ms. These are measured
proof-layer timings, not complete per-mode API latency. Timing varies by runner;
the cooperative budget can overshoot by one indivisible local board operation.
No additional model calls are made. No clocked-game Elo gain is established.

## Tests and reproduction

Run `python -m unittest tests.test_v12_policy -v` for seven tests: an attack
outside the old top-four proof roots; the archived rook sacrifice; unchanged
ordinary preferences; interruption safety; draw-claim defense and board-history
preservation; unchanged Bullet distribution/depth/neural board counts; and
model-free book access. The full Tal regression suite passed 114 tests.

Use the existing environment/checkpoint, without substituting a model:

```sh
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1
python -m research.v12.evaluate_policy
python -m research.v12.attack_screen
python -m research.v12.verify_followup
```

The evaluator's checkpoint path is local; point `CHECKPOINT` at the same frozen
DSC-150M file when reproducing elsewhere. Expected SHA-256:
`66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24`.
The original manifest binds policy sources and archive; raw paired distributions
and proof trees are retained in `policy-v1/`. No knobs were tuned on qualification
positions. The candidate is not promoted by this limited evidence.

Highest-leverage next check: a bounded, paired clocked-game comparison against
frozen engine-free v11. Keep historical sequence retention as a separate gate;
one improved mating opportunity cannot establish either Elo or overall identity.
