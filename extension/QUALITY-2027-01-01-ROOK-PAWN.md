# Four-piece practice endings

**Recommend the incremental patch for integration testing.** It avoids two verified losses in rook versus pawn positions. It preserves all supported winning and drawing moves and the relative weights of all remaining choices. It leaves quiet promotions unresolved. There is no estimate of game win rate or rating from this audit.

## Revision and limits

Started with production 5b87a05c4cbf693380285c4507c9c59e8591d807 plus the complete eight-commit archive through 8b42cb816da7f6edfc7af9eeb16fbd2c5c90a1c6. Verified archive SHA-256 a6b89e72b07e7e6a4003cbba0081e594e9291785e48eaadf485a945ca56e0d0b. Replaying with git am produced local tree c79e350d47375eaee8d60b59134a455d55ca90b0. Detached incremental commit 9b385d74ae75b76c07111f051894511c53226371, patch SHA-256 452fa1ddbfc8e37a073e5a76cdffd1a781fc5279697693c17525afa5e6a87a04. git apply --check passed against the replayed eight commits. Production branch untouched. No push, deployment or live games.

## Why this narrow rule

The final selector runs the existing immediate-loss guard first. The added filter acts only with four pieces, the rook side moving against a pawn one step from promotion, the pawn's king off the promotion rank, and a supported capture of that pawn. Capturing leaves at least a draw. Castling rights, near-claim halfmove counters and repeated candidate positions are handled conservatively. Two opposing replies can remove a move.

* The opponent can promote straight to a queen with check and the rook side has no legal capture. Syzygy returned a loss for the rook side in all 118,932 qualifying KQvKR positions enumerated with a black queen on a1–d1 and its king off rank one. File reflection and rank/color reversal cover the rest. The last-rank king exclusion matters because some checking promotions draw.
* The opposing king can take the rook without occupying the promotion square. The remaining king is more than two squares from promotion and more than one from the pawn, measured by king distance. All 22,316 qualifying legal KPK positions returned a loss for the bare king.

These tablebase outcomes assume optimal play. Both replies reset the halfmove counter. The patch has no runtime tablebase or network dependency. No style or clock routing changes. The filter neither adds policy support nor selects a single preferred defense. An independent stress test with 1,000 seeded roots plus mirrors examined 34,778 legal moves with equal weights. Every one of 4,674 rejected moves lost by tablebase, with a nonlosing alternative available. 1,002 of 2,000 orientations changed.

## Paired Toby evidence

Observed synthetic clocks were 90 seconds per side in Tal Rapid 10+0 and 3 seconds in Hikaru Bullet 1+0. The checksum-pinned local Toby 2.1 worker supplied 124 frozen policies on 31 roots plus mirrors. Scored each policy in both selector paths. Both paths gave the same aggregates. Percentages are mean policy mass preserving the root Syzygy win or draw.

| Family | Roots before mirroring | Tal before → after | Hikaru before → after |
|---|---:|---:|---:|
| Original draw |1|30.97 → 90.29|100 → 100|
| Independently seeded legal positions |18|90.38 → 92.23|98.36 → 98.40|
| Additional positions selected for checking-promotion threats |12|88.94 → 93.25|95.84 → 96.89|

The 18 independent roots require a rook capture on the seventh rank, 12 defended and six undefended. The additional 12 stress roots were selected by geometry, without consulting model probabilities. Across the two nonfixture families, mean win retention was 94.13 → 94.69% and draw retention 93.03 → 95.74%. Mirrors and path replays are paired controls. There were no measured WDL regressions. Conditional odds among surviving moves matched within 1e-10. This establishes a limited preservation property, not broader style fidelity.

In 8/8/8/8/8/6k1/R6p/4K3 w - - 0 51 both Ra3+ and Rxh2 still receive weight. Rg2+ allows Kxg2 and a lost pawn ending. Most rook retreats allow h1=Q+. Ke2 and Kd2 still lose to quiet promotion and remain possible. The patch deliberately leaves those unresolved because a blanket promotion penalty would remove valid resources in other positions.

Median selector CPU was 4.166 → 4.352 ms across 248 paired rows, with median paired change +0.135 ms. Six interleaved process CPU samples per version after warmup, excluding worker inference and HTTP. This is local cost on targeted endings.

## Practice entry and tests

FastAPI TestClient exercised both revisions with a real Toby worker and a stub for unrelated DSC startup. Through local /move Tal draw mass was 30.96 → 90.33% in the white orientation, and Hikaru stayed at 100%. Also used /practice/api/start and /practice/api/move with a test-only server-side board before e6e7, three seconds on Black's clock. The server passed the actual 3.0 to the Hikaru Bullet selector. Draw mass after that legal move rose from 98.61 to 99.83%. Both sampled replies preserved the draw. The standalone board is Hikaru-only. No public FEN input was introduced. Preparation was disabled in this test. One concurrent run returned practice unavailable. The complete before/after check passed serially. No deployed browser, full games, real DSC fallback or network latency verified.

144 tests and 153 subtests passed. One real DSC model test was skipped because the separate model was unavailable. Two dependency warnings. The patch adds ten offline regression cases.

## Reproduce from the evidence archive

Use Python 3.12, chess 1.11.2, NumPy 2.3.5 and repository dependencies. BASE is the replayed eight-commit directory, TRIAL is a separate copy with the incremental patch applied, E is the absolute extracted evidence directory. Syzygy regular files in /tmp/tb are from niklasf/python-chess data/syzygy/regular with recorded hashes. The local pinned worker is /tmp/toby with worker.mjs and the assets from players/toby/install.sh. Run serially. Optional captures write fresh files next to the scripts, so use a copy of the evidence.

```sh
export PYTHONPATH=/tmp/py:.
cd "$TRIAL"
python "$E/broad.py"
python "$E/pawn.py"
python "$E/verify.py" /tmp/tb
python "$E/score.py" "$BASE" /tmp/tb
TOBY_DIR=/tmp/toby python -m pytest -q profiles/test_{rook_escape,conversion,extension_play,clock_mode,alter_egos,isolated_board,book_isolation,server_plans,toby,toby_style,player_history}.py profiles/test_dsc_native.py::DSCNative::test_isolated_player_samples_from_game_rng profiles/test_dsc_native.py::DSCNative::test_instant_practice_move_requires_requested_turn
(cd "$BASE" && python "$E/route.py" /tmp/toby > "$E/eight-entry.json")
python "$E/route.py" /tmp/toby > "$E/four-entry.json"
python "$E/entry_score.py" /tmp/tb
# Optional recapture before rerunning score.py
python "$E/cases.py" /tmp/toby
python "$E/target.py" /tmp/toby
```

## Integrated with v60

The root integrated the separate rule after both existing final mate guards instead of replacing either. Replayed all 124 frozen actual Toby policies over both practice paths (248 pairs) using the saved Syzygy labels. Exact displayed aggregate values reproduced on both paths; no loss in outcome preservation per row and conditional odds among surviving alternatives conserved. Actual local combined suite 141 tests passed, one skipped, 148 subtests passed. The rule is a narrow verified chess technique, not an external engine or runtime tablebase. No deployment of this follow-up yet; allow the current v60 rollout to resolve first and do not claim empirical human fidelity or overall win-rate improvement.
