# Final bounded offline practice audit (Jan 1)

## Verified input fixes

The hosted `/players` board subtracted elapsed time for display, then sent the stale turn-start clock to the backend. Reuse one remaining-clock calculation for display and model payload, including paused submission, initial move, both colors, both players, and zero-clamping. Actual active-game opponent identity and time control are now retained in header/PGN when the next-game dropdown changes. No change to pacing, network retries, route restrictions, or live competitive play. `node tests/test_hosted_practice_clocks.js` validates the actual script in a mocked isolated DOM and clock.

## Real frozen-policy replay

With all five candidate patches, independently scored 449 earlier offbook actual Toby decisions across 12 legal generated games (same sampled input paths; not independent games against a human). Compared original production 5b87a05 to current local candidate. Same legal move list, model vector, learned style head, and synthetic observed clock per row. Fourteen escapable positions had positive probability of an immediate opponent mate in production; zero in candidate, on both hosted-practice and extension selection paths. Eight positions had no legal escape. Both modes select the one supported mate opportunity at 100%. 18 distributions changed in hosted practice and 26 in extension. Exactly two hosted and three extension seeded samples differed.

Short actual continuations from the three extension divergences, independently starting on the shared original board, using the same greedy raw Toby opponent and deterministic seed, ten plies max (censored, not a draw). These are selected diagnostic branches, not complete game or strength statistics:
- Tal 5101 ply95: old ...f4 Rf8#; new ...b6+ Kxc6 ...g5 Rf8#. Both lose; immediate mate deferred one turn.
- Hikaru 5103 ply45: old ...cxd5 Qc6+ ...Qb7 Qxb7#; new ...Nb8 survives the ten-ply diagnostic window. No winning claim.
- Hikaru 6102 ply54: old Nf6+ reaches ten-ply cap; new Qd2 leads to mate against the greedy opponent at ten plies. Qd2's actual selection mass remained 7.2165%, while c4 rose 46.73%→55.63% and Nf6+ fell 42.79%→33.89%; shared draw lands on another move. This is a genuine mixed branch result, not a proven Qd2 weight uplift.

## Independent reviewers and limitations

All 3,012 historical opening-book entries checked for legal support and immediate mate exposure; no issue verified. Native Toby preset routing correct, no worker fallback or double temperature. Phone and Chrome intent differ intentionally; broader style emphasis is not proven improvement merely because a small exposed sample has higher historical move matching. No blanket change.

Correction to earlier material evidence: in 31...Qc2 32.Qxf4?? Qg2#, the bishop capture is *not* clean. The published Qc2 −530cp reference evaluation and reduced uplift were reproduced, but shallow material alone does not establish its tactical refutation. c7 also remains unresolved. Do not equate reported reference weakness with a proven clean capture. Historical Tal continuation Nf6/Re1/Rf4 remains low joint support (0.0784%) in exposed sample; no further generic suppression or memorized move override. Six specialist reviews were deliberately narrow and rejected changes lacking evidence. No general human-likeness or Elo claims, no live deployment.

Reproduction archive stores all 898 decisions, earlier frozen raw and legal histories are in the full-game evidence archive, and selected branch results. The script uses actual local pinned Toby inference only on previously unseen branches; no runtime external analysis.

## Tactical classification correction

`counterplay` previously stopped at the first dangerous checking reply even if the later legal reply proved mate. In `8/6Q1/3b4/1n2r3/8/2q5/7k/3K2R1 b - - 0 1`, Qd4+ is classified as a fork and Qd3+ as mate. Now prioritize proven mate, preserving material classification if no mate exists. Separate regression verifies both classifications and unchanged board. Independent 30 frozen historical controls and 449 replayed decisions stayed exactly unchanged; root reran both practice paths and obtained identical 898-row aggregate results. Final selected suite **129 passed, 1 skipped, 148 subtests passed** with the installed Toby worker, plus both Node clock fixtures. No proven net overall game-performance gain; no production mutation.
