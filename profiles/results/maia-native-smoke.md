# Maia-native practice verification

This branch supplies two Stockfish-free practice entry points: the local CLI
and the loopback HTTP service. The existing opt-in demo practice handler also
uses the native selector. The previous Stockfish-assisted comparator remains
optional and separate; the existing live userscript and legacy move route
are not part of this verification.

## Checks with the real release weights

Setup verified the published Tal and Hikaru weight digests before packing.
The standalone HTTP test loaded both models, processed legal UCI history and
returned legal moves with process creation explicitly blocked. It reported
both profiles as verified, zero engine calls, and null engine scores. The
tests also cover taking immediate mate, finding a defense outside the
initial shortlist, reporting already-unavoidable immediate mate, handling
fivefold repetition, and keeping same-FEN transpositions with different
histories separate in the inference cache. Native style fixtures test
quiet coordination and a plausible offer for Tal, and a viable fork and
passed-pawn technique for Hikaru.

## Full self-play smoke

Tal (White) and Hikaru (Black) played one 150-ply game to checkmate through
the standalone HTTP entry point, with the full move history replayed on each
request. All 150 moves were legal and there were zero engine calls; process
creation was blocked throughout. The guard rejected immediate-mate lines
on three requests, reported one unavoidable immediate mate, and played the
final mate. This is a functional integration check, not an Elo match.
Median warm request compute in that run was 623 ms, including 2.6 ms median
guard work. Those local timings are not a production or bullet benchmark.

## History ablation on the repository Tal diagnostic

This is the same 21 deliberately difficult, previously exposed sacrifice
positions used in the earlier report. Both model checkpoints used the
Maia-native selector in deterministic mode. Each position was checked with
a bare FEN and with the verified game prefix; Maia saw at most seven actual
prior plies. A bare FEN does not acquire a fictional move history.

| Result | FEN only | Actual recent history |
| --- | ---: | ---: |
| Tal matched the played historical move | 4 / 21 | 5 / 21 |
| Hikaru matched that same Tal move | 3 / 21 | 4 / 21 |
| Tal and Hikaru chose different moves | 3 / 21 | 6 / 21 |
| Tal shortlisted the played historical move | 15 / 21 | 16 / 21 |

All 84 picks across profiles and input modes were legal and used no engine
subprocess. The history change affected real output on these positions,
but these figures don't establish unseen fidelity, playing strength or fair
cross-player comparison. The phase and selection bias are substantial.

## Limits

The rules catch immediate mate, not arbitrary forcing sequences. The
material penalty is a soft check on certain simple captures, not a proof
that a sacrifice works. There is deliberately no synthetic centipawn
score. The last eight boards feed Maia; the full replay in the standalone
API separately retains legality and automatic draw history.
