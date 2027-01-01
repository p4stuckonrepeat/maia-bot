# Checking replies in isolated computer practice

Local experiment only. Production baseline 5b87a05c4cbf693380285c4507c9c59e8591d807 on two-profile-calibration. Candidate reconstructed from the Library patch headed fc350d7cb72bda04ae1f5d65e8bdd465b382db28. Apply this incremental patch on that candidate. No production changes.

Seven new diagnostic positions in four related groups, separate from the published development excerpts. Three opening lines replayed from the initial position, four composed positions with no prior history. The cases were selected for diagnosis and include related controls. They are unsuitable for population, Elo or general strength estimates.

## Frozen Toby replay

Using both presets and all legal moves, the baseline and candidate produced identical normalized distributions in all 14 cases. The incremental patch changed one. In the Légal trap after 1.e4 e5 2.Nf3 d6 3.Bc4 Bg4 4.Nc3 g6 5.Nxe5, Hikaru's 5...Bxd1 permits 6.Bxf7+ Ke7 7.Nd5#. Its probability went from 4.315% to 1.639%. The other changes were dxe5 68.894% to 71.449%, Be6 23.648% to 24.525%, and d5 3.144% to 2.388%. The reference scores those three alternatives at -174, -181 and -312 cp from Black's perspective. The position is still difficult. No most likely move changed in the 14 rows.

## Controlled confidence stress

Each pair was separately assigned 88% and 12% at the selector input, with no tail. Numbers below are final percentages for the first move. These artificial priors test the selector's response to a confident mistake. No claim that Toby favored these mistakes.

| Pair | Tal baseline and candidate | Tal revised | Hikaru baseline and candidate | Hikaru revised |
|---|---:|---:|---:|---:|
| Bxd1 / dxe5 | 87.57 | 5.25 | 85.80 | 5.15 |
| a3 / h3 | 88.00 | 5.28 | 88.00 | 5.28 |
| a6 / Qxf2+ | 76.30 | 4.92 | 76.48 | 4.93 |

The back-rank trap allows Qe1+ Rxe1 Rxe1#. Quiet h3 gives the king an exit and scored 0 cp. With h3 already played, a3 scored +8 cp and both profiles' distributions were unchanged. In the smothered position a6 allows Qg8+ Rxg8 Nf7#. Qxf2+ avoids this sequence but still scored -127 cp. The queen offer from the attacking side forces mate, and Nxe5 in the pin position scores +160 even against dxe5. Both offer distributions were preserved in both modes. Tal's model chose Nf7+ most often instead of Qg8+ in the queen-offer control. The engine found a longer win after Nf7+.

Unresolved non-check reply in the Blackburne Shilling line. Nxf7 allows Qxg2 followed by material loss (-486 cp versus -67 after castling). The stress trial still puts 97.97% on Nxf7 in both presets. With real model weights the revised Hikaru probability is 8.50%, Tal below 0.01%. A blanket penalty for material offers risks losing sound attacks.

## Scope and reproducibility

The existing counterplay scan sometimes proves forced mate yet skips the penalty below 20% or 25% alternative mass. Tal Rapid now uses a fallback below its gate. Other play uses direct redistribution when only mating threats were flagged and no winning tactic was identified. Only previously screened alternatives without flagged dangers can receive that transfer, with at least 8% combined weight. The 6% retained fraction follows the existing immediate-loss penalty and increases under bullet clock pressure. These are engineering choices, not calibrated rates. The normal later selector stages can still affect the final distribution. No new search or engine dependency in selection. The scan still skips checks with four or more defenses, can stop on a fork, and can miss unreviewed moves and quiet threats. Surviving the scan does not establish safety.

The companion archive contains raw.json with all legal UCI lists and frozen Toby 2.1 predictions, three normalized SAN distributions, and reference.json. Stockfish 15.1 Debian 15.1-4 amd64 GPLv3+, one thread, 16 MiB hash, fresh game per child, 100000 nodes per selected continuation. Signed cp and mate distances are from the original mover's perspective after the move. Finite searches are estimates. Unit tests independently enumerate legal checking continuations and every defense for the trap witnesses. The engine is used only in the offline reference command.

From each checkout root, set AUDIT to the absolute path of the revised players/audit_forcing.py and DATA to the extracted results directory. Use Python 3.12 with chess 2.1.0, numpy 2.6.0 and repository dependencies. The optional capture command uses the installed players/toby worker and six assets verified against install.sh. Hikaru uses 60+0 with both clocks at 30, Tal 600+0 with unknown clocks. No repertoire hits.

```sh
# Optional from revised checkout, use a fresh DATA directory for recapture
PYTHONPATH=. python "$AUDIT" capture "$DATA" "$TOBY_DIR"
# Run once in each corresponding checkout, LABEL = baseline, candidate or revised
PYTHONPATH=. python "$AUDIT" score "$DATA" "$LABEL"
# From revised checkout
PYTHONPATH=. python "$AUDIT" reference "$DATA" "$STOCKFISH"
TOBY_DIR="$TOBY_DIR" python -m pytest -q profiles/test_extension_play.py profiles/test_forced_defense.py profiles/test_alter_egos.py
```

71 selected tests and 4 subtests passed with Toby installed. Full game evaluation and endgame work excluded.
