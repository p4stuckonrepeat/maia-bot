# Maia-native practice verification

This branch supplies Stockfish-free practice entry points: the local CLI,
interactive solo play,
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

In the original coached mode, Tal (White) and Hikaru (Black) played one 150-ply game to checkmate through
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
original coached Maia-native selector in deterministic mode. Each position was checked with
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

## Player signature follow-up

The default player mode now keeps choices within the selected player's own
Maia shortlist and applies a bounded learned tie-break from the other
profile. It does not apply the coached material preferences or mate rules.
Solo play samples only plausible moves from the selected model; there is
no independent blunder probability, quality floor, or engine veto.

On the same exposed stress panel with actual history, deterministic Tal
matched 6/21 moves in signature mode vs 5/21 raw and 5/21 coached. Hikaru
matched 4/21 Tal moves in all three modes. The profiles chose differently
8/21 times in signature mode, vs 7/21 raw and 6/21 coached. In
Varasdy–Tal, Berlin Open 1986, the tie-break selected Tal's actual
21...Bg4 rather than the raw profile's 21...a4. This is one useful example,
not validation of both personalities. One fixed seeded sample showed no
Tal exact-match gain.

On a further 24-position public development sample, signature lost one Tal
match and did not improve Hikaru. Across all 45 positions, the two profiles
differed on 13 signature positions vs 11 raw; signature changed only 3 of
90 deterministic profile decisions. A sampled comparison on one fixed
seed differed on 18 signature positions vs 17 raw. These archives can
overlap training. More disagreement is not itself better imitation.

All 42 targeted checks passed with the real release weights. The solo CLI
played a verified legal opening reply with each profile and preserved
history. The absence of Stockfish here is established by subprocess-blocked
runtime tests, independently of any fidelity metric.

Optional local performance experiment, real weights with one CPU thread,
24 uncached FENs: median individual policy inference was 414 ms with
packed weights and 135 ms with resident FP32. The raw top move was unchanged
on all 24 positions, while warm process memory rose from 617 MiB to
923 MiB. This isolates inference, not game or service latency. Packed
weights remain the default.

## Limits

Only coached mode applies the immediate-mate rules; they do not catch arbitrary forcing sequences. The
material penalty is a soft check on certain simple captures, not a proof
that a sacrifice works. There is deliberately no synthetic centipawn
score. The last eight boards feed Maia; the full replay in the standalone
API separately retains legality and automatic draw history.
