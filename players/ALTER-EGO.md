# Toby 2.1 and Gaby practice profiles

The two standard presets now implement the Prime workflow from [Siby Alter Ego](https://github.com/Yosha87/Siby/blob/a3e0aa6dfc78888386358f911d706b0323f9a258/siby/tcl/moderne/alterego.tcl). This is an independent server implementation. No desktop GUI is required.

| Preset | Gaby player | Year | Toby rating input | Games | Positions |
|---|---|---:|---:|---:|---:|
| Rapid | Tal, Mikhail N | 1958 | 2695 | 430 | 829 |
| Bullet | Nakamura, Hikaru | 2015 | 2799 | 1,888 | 2,183 |

Select the highest classical estimate with a margin of at most 100 in gaby.sbc. Tal's 1958 estimate was 2695 with margin 41, before official ratings. Nakamura's 2015 estimate was 2815 with margin 33. Siby gives priority to the [annual mean of official classical lists](https://github.com/Yosha87/Siby/blob/a3e0aa6dfc78888386358f911d706b0323f9a258/siby/tcl/moderne/fide.tcl) when available. His 2015 FIDE monthly ratings average 2799.42 (ID 2016192). Ratings are conditioning inputs. They do not measure performance of this service.

## Reproducing the repertoires

Use the [Gaby manifest](https://gaby.tribychess.org/gaby_manifest.json) and the 2026-11-12 complete base (SHA-256 `9bda6b1adc43a84888202f063abe9fdf25f8352ed4dafde2e79d32d3895ce460`). Export the two exact names above, both colors, with GabyPart tags and main lines, as a single UTF-8 PGN using SCID. Run `python players/build_alter_egos.py EXPORT.pgn`. The output is profiles/alter_egos.json. The rating check used Gaby's December 2026 FIDE history pack (SHA-256 `5b216d04a11605923c12a2682e54d48de5cd199a8112b5f91f9b6463f8fe08d3`).

Include games through the selected year. Use the first 40 plies with an age half-life of three years. Exclude positions appearing only once. At 20 or more observations discard moves below 5% of weighted support. Sample proportionally from the surviving moves. Keys include turn, castling rights and legal en passant. Full history keeps a player out of book after their first uncovered turn. For partial histories only the observed portion can be checked.

Outside the repertoire the service samples the official [Toby 2.1 JS port](https://github.com/Yosha87/Toby/tree/868cdbba26e4568732ac3a828548c8e902a2048a/js) with masked value inputs and equal opponent rating. It uses Bullet online at temperature 1.2 and Rapid OTB at 1.0. The Fly build retains the optimized CPU kernels. No Stockfish, legacy player reranking, synthetic errors or automatic reply chains are used. Player-specific information outside the repertoire consists of the rating. The separate explicit custom-difficulty API is unchanged. The earlier presets remain available in Git history.

## Data attribution and terms

Based on Gaby © Yosha Iglesias, [gaby.tribychess.org](https://gaby.tribychess.org/). Part A (Lichess and Wikipedia) is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Part B (Lumbra's Gigabase, OlimpBase and other sources) and computed rating libraries are [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Credit to [OlimpBase, Wojciech Bartelski](https://www.olimpbase.org/utils/copyright.html). Both opening extracts used Part B only. The derived profiles are weighted, filtered statistics for noncommercial practice, distributed under CC BY-NC 4.0. No endorsement is implied. See also [Toby's model and software notices](https://github.com/Yosha87/Toby).
