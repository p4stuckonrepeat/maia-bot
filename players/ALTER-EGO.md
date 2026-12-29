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

## Personalized policy after the opening

The [official Toby 2.1 JS port](https://github.com/Yosha87/Toby/tree/868cdbba26e4568732ac3a828548c8e902a2048a/js) still supplies every off-book distribution. Its network is frozen. It receives masked value inputs, equal opponent rating, Bullet online at temperature 1.2 or Rapid OTB at 1.0. The Fly build retains the optimized CPU kernels. The explicit custom-difficulty API is separate and unchanged.

Starting on ply 20 (White's move 11), each player has a trained residual network on the legal move distribution. The network has a linear path and a five-unit tanh layer. Inputs include Toby confidence, relative move probability, piece type, direction, exchanges, king proximity, new attacks and defenses, piece continuity, material phase and Bullet clock pressure. Tal lacks move clocks, so the Tal adapter omits clock pressure. Centering features under the frozen policy makes the adjustment relative to the available choices. Each log-weight changes by at most 0.85. Illegal moves and zero-probability moves cannot gain mass. There is one draw from the adjusted distribution. No secondary selector, Stockfish or separate blunder generator runs.

The year in each preset refers to its book and rating. Tal's adapter uses his broader Gaby Part B career archive across time controls. Hikaru's uses public January–June 2025 Chess.com 60+0 games. Neither profile models a single historical year exactly. Performance at the input Elo has not been established.

### Reproducing the adapters

Use the full Gaby SCID export described above, retaining games after the book cutoff. Save public monthly JSON from https://api.chess.com/pub/player/hikaru/games/2025/MM with the two-digit month. Use June first and then January through May for the same seeded sample order. Install the service's Toby worker, NumPy, python-chess and SciPy. From the repository root run

```sh
set -- 06.json 01.json 02.json 03.json 04.json 05.json
python -m players.collect_styles /path/to/toby turns.jsonl export.pgn "$@"
python -m players.style_prior priors.json export.pgn "$@"
OPENBLAS_NUM_THREADS=1 python -m players.fit_styles turns.jsonl priors.json --output profiles/toby_style.json
python -m players.audit_styles turns.jsonl priors.json
python -m players.confirm_tal /path/to/toby export.pgn turns.jsonl priors.json confirm.jsonl
python -m players.audit_styles confirm.jsonl priors.json
```

The game ID is a digest of the complete move sequence. Duplicate games share a partition. The collection samples up to six turns per game with a seeded shuffle, deduplicates position keys, skips single legal moves and interleaves players. The fit excludes Gaby records outside Part B using the list in priors.json. Codes 0–5 train, 6–7 select regularization and prior strength by log loss, and 8–9 are held back. The final fit uses 0–7. The preference prior estimates how the player and their opponents differ in the same games with equal numbers of moves per side. It can reflect differences in skill or position as well as style. The training scripts export only the fitted heads for serving. Existing opening books and Toby pretraining may have seen historical games, so the split tests the adapters alone.

### Revision 41 evaluation

The original replay drew 4,800 positions. Filtering out non-Part-B Tal games left 1,908 Tal and 1,919 Hikaru turns to fit the heads. The matched preference data contained 64,068 Tal and 25,119 Hikaru moves plus the corresponding opponent turns, from 2,567 and 890 training games respectively. Both validation sets favored a regularization coefficient of 50 and full prior strength.

Hikaru's 488 test decisions from 197 games gave the following results. Lower log loss and Brier scores are better. Expected sampled agreement is the mean probability placed on the actual move.

| Metric | Toby baseline | Hikaru head |
|---|---:|---:|
| Log loss | 0.98844 | 0.95685 |
| Brier | 0.45656 | 0.44892 |
| Most likely move matches | 66.39% | 66.39% |
| Expected sampled agreement | 50.97% | 54.84% |

The paired 95% game-bootstrap interval for the log-loss change was −0.0494 to −0.0147. The Brier interval included zero. Some improvement can come from probability calibration alone. This is a prediction benchmark, with no Elo or human indistinguishability claim.

Tal's initial head improved validation but worsened test log loss from 1.04682 to 1.05756 on 466 decisions. We reduced the Tal head's two output paths to 35% scale and froze that choice before replaying additional games. The original Tal test is therefore development data.

The frozen Tal adjustment was then checked on 545 different decisions from 274 games absent from both earlier samples and the preference prior. Expected sampled agreement rose from 51.84% to 52.28%, top-choice agreement slipped from 62.02% to 61.65%, log loss went from 1.05128 to 1.04872 and Brier from 0.47785 to 0.47656. The log-loss interval included zero. Excluding five turns still in the opening repertoire left 540 decisions with sampled agreement rising from 51.96% to 52.40%. Evidence for Tal is mixed. On an unloaded local CPU the median adapter computation was under one millisecond per position, excluding Toby inference.

## Bullet preparation

The server considers one predicted opponent move per turn. It can be a forced move, a capture of the last piece moved, an advanced pawn in a short-clock race or a unique king approach to a promotion square. Except for a single legal answer, the prepared reply must have at least 88% policy support (75% with five seconds or less). It must also be a recapture, mate, forced answer or eligible pawn push. Immediate counterpromotions, exposed material and mate in one cancel preparation. These are conservative one-ply checks and cannot establish deeper tactical safety. Busy workers skip optional work. A miss returns to the ordinary live model.

On the 488 Hikaru test turns, the anticipated move matched the preceding move 66 times. Of those, 17 met the policy and safety requirements, and 16 of those replies matched Hikaru. This offline check reuses the recorded post-trigger policy. It excludes speculative scheduling and network latency. Live games can have fewer hits.

The server-owned /practice board ties speculation to the current session revision and stores no client-submitted plan. It allows up to three queued human moves, legal-checked one at a time. The /players board uses one human premove per turn. The Play Bots extension shows manual arrows only. Conditional previews require server confirmation and the exact projected position. Saved lines take priority.

## Data attribution and terms

Based on Gaby © Yosha Iglesias, [gaby.tribychess.org](https://gaby.tribychess.org/). Part A (Lichess and Wikipedia) is [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Part B (Lumbra's Gigabase, OlimpBase and other sources) and computed rating libraries are [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Credit to [OlimpBase, Wojciech Bartelski](https://www.olimpbase.org/utils/copyright.html). Both opening extracts used Part B only. The derived profiles are weighted, filtered statistics for noncommercial practice, distributed under CC BY-NC 4.0. No endorsement is implied. See also [Toby's model and software notices](https://github.com/Yosha87/Toby).

## Revision 42 clock replay and practice reliability

Toby encodes clock pressure only when both clocks are known. The 6.1.0 browser client sent one clock. Version 6.2.0 passes both identifiable, visible Bullet clocks to /move and /premoves. Missing values stay unknown. Both clocks are in the coalescing key. The hosted boards already supplied the pair. The neural heads, opening books and time control presets are unchanged.

Run `python -m players.audit_bullet_clocks turns.jsonl /path/to/toby` with the original v41 replay and worker. Use `python -m players.short_clock_replay turns.jsonl /path/to/toby "$@"` with the same six monthly files. The first comparison uses stored paired-clock predictions and reruns the one-clock baseline. The short-clock check reruns both policies on up to five extra positions per held-out game with at most ten seconds left, excluding all positions in turns.jsonl.

| Sample | Clocks | Log loss ↓ | Brier ↓ | Top move match | Expected sampled match |
|---|---|---:|---:|---:|---:|
| 488 turns from 197 games | One | 1.01671 | 0.46967 | 64.34% | 53.00% |
| Same turns | Both | 0.95685 | 0.44892 | 66.39% | 54.84% |
| 88 extra turns from 19 games | One | 1.68546 | 0.64220 | 51.14% | 39.34% |
| Same extra turns | Both | 1.63004 | 0.63325 | 47.73% | 39.35% |

The small time-pressure sample has three fewer exact top choices despite lower log loss. The extra positions can share games with the main sample. The comparison measures availability of the right context in the browser client and does not establish a strength increase.

A single legal move bypasses inference and reports `src=forced`. On /practice, the server handles model admission delays outside both clocks. Prepared or forced replies can skip admission. Browser premoves are submitted as soon as the server's new legal list permits. Transport time can still cost clock time. The board supports drag, tap, undo and cancellation. The /players board skips unneeded speculative calls on quiet turns and retries a busy opponent once before offering manual retry.

### Revision 44 for extension moves

The Play Bots presets continue to sample one Toby distribution outside the historical book. Tal checks immediate material losses across the board, including countercaptures, promotions and checking knight forks. An attack that continues after a sacrifice can keep its weight. The test is shallow and can miss compensation or a longer combination.

For Hikaru, one or both clocks may be missing. The Toby encoder masks both time features if either clock is absent. For the 60+0 Bullet preset, the model fills gaps by interpolating paired medians at the current ply. It keeps all observed readings, including zero. These estimates affect the model's choices only. The original request still governs timing, exact reply eligibility and caching. For quiet decisions with multiple credible moves, the model spreads some of the favorite's weight across up to five candidates after checking for immediate losses. This adjustment fades under time pressure.

Recompute the median table with the six archives from the adapter recipe above.

```sh
python -m players.extension_clocks 06.json 01.json 02.json 03.json 04.json 05.json
```

Local comparisons used the same recorded positions with both versions. The following percentages are mean probabilities over legal moves.

| Sample | Measure | v43 | v44 |
|---|---|---:|---:|
| 1,300 Tal decisions | Weight on moves flagged for a loss of at least three pawns | 0.91% | 0.67% |
| 788 Hikaru decisions with clocks | Weight on the favorite | 66.45% | 64.54% |
| 300 Hikaru decisions with at most ten seconds left, clocks withheld | Weight on the favorite | 66.70% | 56.98% |

The material check used the separate four-ply, 64-node `tactical_balance` in `players/src/bullet_net.py` on moves with at least 0.05% v43 probability and the recorded move. It also flags some sound sacrifices. Tal's overall Brier score was essentially unchanged and log loss rose from 1.058 to 1.062. Hikaru's short-clock Brier score with clocks withheld improved from 0.676 to 0.646. The short-clock sample deliberately oversamples time scrambles and includes games from the clock training archive. Several historical samples were also used during development. These are diagnostic results, with no Elo estimate.

### Revision 45 for all three preset clients

The Play Bots extension, /players and /practice now use the same off-book adjustments, including when evaluating a possible prepared reply. On v44 the hosted boards bypassed the extension adjustments. Actual preparation still requires the existing exact trigger, confidence and safety checks. Explicit custom difficulty stays on DSC. On the hosted board Tal now budgets time for off-book rapid moves when a clock is supplied. Bullet and instant requests still have no added server wait.

The books, Toby weights and fitted heads are unchanged. The new rules are hand-tuned preferences. Starting at ply 8, consider up to seven plausible moves after checking immediate replies. Exclude flagged exchanges, checking knight forks, immediate mate concessions, promotions and immediate draws from the extra redistribution. Keep the existing distribution when in check, when the favorite is a recapture, when mate in one is available, or when the favorite already has at least 92% support. A move below 7.5% needs a positive style signal to enter the pool. The absolute floor is 3.5% and the relative floor is 8% of the favorite. Keep total pool mass fixed. A single weighted draw still chooses the move.

* Tal favors king pressure, pawn breaks and threats. A supported offer near the opposing king retains more of its probability even when the exchange check is pessimistic.
* Hikaru favors prepared squares, newly opened routes, reinforced targets, captures and advanced pawns. A quiet reversal is less attractive. Extra variation fades in a scramble.
* For example, after `1.e4 c5 2.Nf3 d6 3.d4 cxd4 4.Nxd4 Nf6 5.Nc3 a6 6.Be3 e5 7.Nb3 Be6 8.f3 Nbd7 9.Qd2 b5 10.g4 h6`, a controlled two-move test starts Nd5 and Bg2 at equal weight. Tal gives Nd5 about 63% and Hikaru gives Bg2 about 60%. This isolates the preference rule from Toby's actual prior.

#### Replay

Use [PGN Mentor's Tal archive](https://www.pgnmentor.com/players/Tal.zip) and [Hikaru's July 2025 archive](https://api.chess.com/pub/player/hikaru/games/2025/07) saved as Tal.zip and july.json. Use the optimized Toby worker from the service build. Run from the repository root with TOBY_DIR set to its directory and Stockfish 15.1 on PATH.

```sh
unzip -p Tal.zip | iconv -f latin1 -t utf8 | sed 's/"Tal, Mihail"/"Tal, Mikhail N"/g' > tal.pgn
python -m players.collect_styles "$TOBY_DIR" turns.jsonl tal.pgn july.json --turns 1600
baseline=$(mktemp -d)
git archive 6f4aaafa8dd7e8ee2964fca9143041d510a5e1c9 profiles bot | tar -xf - -C "$baseline"
PYTHONPATH="$baseline" python players/audit_preset_choices.py turns.jsonl --stockfish stockfish --split 800
python -m players.audit_preset_choices turns.jsonl --stockfish stockfish --split 800
```

The 1,600 frozen Toby predictions yielded 1,594 off-book positions. These are mean probabilities across the same positions, including any turns with only one credible move. The model favorite can differ from the engine's first choice. Recorded Tal and Hikaru moves agreed with Stockfish at depth 10 on 60.08% and 50.75% of these positions respectively.

| Profile | Revision | Model favorite | Stockfish first | 50+ cp | 150+ cp | Recorded move | Log loss |
|---|---|---:|---:|---:|---:|---:|---:|
| Tal (794) | v44 | 65.12% | 52.81% | 16.53% | 3.60% | 55.25% | 0.9250 |
| Tal | v45 | 63.52% | 52.13% | 17.12% | 3.77% | 54.37% | 0.9278 |
| Hikaru (800) | v44 | 62.29% | 49.54% | 21.08% | 5.55% | 50.82% | 1.0757 |
| Hikaru | v45 | 61.86% | 49.38% | 21.33% | 5.55% | 50.75% | 1.0797 |

The cp columns use a separate depth-8 MultiPV comparison among moves with at least 0.7% raw Toby support plus the recorded and depth-10 first moves. They omit unscored mass (1.05% for Tal, 1.90% to 1.72% for Hikaru). They are shallow estimates, not game review labels. The first 800 turns informed tuning and the remaining turns also informed a correction for rook offers. Games can overlap across halves or with older training sources. The replay shows more varied choices with a small decrease in exact historical agreement. It cannot establish Elo or how human a match feels.

### Revision 46 — choosing imperfect moves with a plan

The server keeps the same books, neural weights, clock inputs, premove rules and single weighted draw. Starting at ply 8, the selector reviews up to ten supported moves for immediate replies. When the favorite passes screening, it drops ordinary non-promotion sidelines below 0.6% of the adjusted weight. Check evasions, known mating positions and lone-king finishes keep their separate handling.

Extra variation now requires a specific cue. The selector checks for new cheaper or unanswered attacks, discovered threats, forcing checks with at most two replies, pawn breaks, knight posts, king pressure, prepared squares, passed pawns, development, captures and defensive resources. A move can have more than one idea. The first recognized one determines the main preference. Tal leans toward attacks and pawn breaks. Hikaru leans toward prepared routes, defenses and passed pawns. A check alone earns no extra variation. High-confidence quiet play remains available. A quiet return to an old square loses weight unless a new threat or defense explains it. The model can still repeat to save a worse game.

After a credible sacrifice, the exchange check looks for mate or a forcing check after acceptance. For example, after Bxh7+ Kxh7, Qh5+ can justify retaining the offer if the checking queen cannot simply be taken and the defense has few replies. A legal queen capture can also justify a deflection. These are shallow tests of the idea. They do not prove the combination works. No Stockfish score enters live selection.

#### Paired replay against v45

Used 399 Tal and 401 Hikaru decisions from 490 games. No complete game sequence occurred in the prior 1,600-turn sample. Five board positions recurred across samples. Use the same Tal export as v45 and [Hikaru's August 2025 archive](https://api.chess.com/pub/player/hikaru/games/2025/08). Save the latter as aug.json. Keep turns.jsonl from the v45 recipe for game exclusion. For the baseline run, copy only the shared labels into a temporary copy of the old selector.

```sh
python -m players.collect_styles "$TOBY_DIR" fresh.jsonl tal.pgn aug.json --turns 800 --exclude turns.jsonl
baseline=$(mktemp -d)
git archive 3d7c2f07a6607086eb45eeac9f82fc212fa1673a profiles bot | tar -xf - -C "$baseline"
cp profiles/extension_plans.py "$baseline/profiles/"
PYTHONPATH="$baseline" python players/audit_preset_choices.py fresh.jsonl --stockfish stockfish --min-prior .001 --ideas
python -m players.audit_preset_choices fresh.jsonl --stockfish stockfish --min-prior .001 --ideas
```

| Expected frequency over the same positions | v45 | v46 |
|---|---:|---:|
| 50–149 cp below the best scored candidate | 14.79% | 14.53% |
| Active idea among those moves | 37.56% | 44.08% |
| No identified idea, simple check, reversal or repeat among those moves | 33.35% | 25.09% |
| Quiet immediate return from an unattacked square | 0.99% | 0.73% |
| 150+ cp below the best scored candidate | 5.66% | 5.43% |
| Stockfish first move | 49.54% | 50.09% |
| Recorded player move | 51.92% | 52.60% |

The analysis weights every move by its probability. Stockfish 15.1 at depth 10 supplies the first move. Depth 8 MultiPV scores the recorded move, the engine favorite and moves with raw Toby support of at least 0.1%. Unscored mass was 0.39% and 0.01% respectively. The 50–149 cp band is an analysis convention. Active ideas include attacks, threats, forcing checks, knight posts, pawn breaks, passed pawns and preparations. The same rules label both versions, so these numbers measure the preference change and cannot establish how a person perceives the games. The stricter cutoff also excluded nine recorded moves, making exact log loss infinite. Brier score rose from 0.4785 to 0.4841. The tradeoff favors coherent play over preserving every rare historical possibility.

### Revision 47 — Hikaru bullet scrambles

The bullet preset can act on a tempting idea and overlook the best reply. It still makes one weighted draw. There is no target accuracy, scripted comeback, result check or live engine call. Tal, explicit rapid play and the opening repertoire keep their previous move selection.

* A clock under 30 seconds gradually increases urgency, reaching full pressure at six seconds. Checks and captures from the last six plies count once each, with half weight for the preceding six plies. Each side can contribute one point for an attacked piece and one for two or more attackers near the enemy king. An ordinary exchange alone adds no urgency. The server recomputes this from the request history, so a series of forcing moves can influence several decisions without storing a game mode.
* Only reviewed moves with at least 1.5% of the adjusted weight and 2.5% of the favorite's weight can get an extra boost. Eligible ideas are captures, forks, forcing checks, threats, king attacks, pawn breaks, passed pawns, preparations and defenses. At full pressure the boost closes up to 78% of the log-weight gap, capped at six times the previous weight before normalization. As confidence rises from 72% to 92%, the effect fades to zero.
* The existing checks for immediate mate, material exposure, promotions, lone kings, check evasions and obvious recaptures take precedence. No extra probability goes to a move solely because it is unusual. These tactical checks have limited depth. A plausible plan can still fail.

#### Position replay

The two v46 replay files give 1,201 off-book Hikaru decisions. The following percentages are mean probabilities on the same positions, using the previous depth-10 first move and depth-8 MultiPV method. The July file uses a 0.7% proposal cutoff and August uses 0.1%. Unscored mass overall was 0.23% in each version. The 399 August Tal decisions were unchanged.

| Sample | Measure | v46 | v47 |
|---|---|---:|---:|
| All 1,201 | Recorded move | 51.96% | 50.92% |
| All 1,201 | Engine first move | 50.33% | 49.06% |
| All 1,201 | 50+ cp below best scored candidate | 21.20% | 22.39% |
| At most 15 seconds left, 78 positions | 50+ cp below | 22.62% | 25.37% |
| Games won below 80 Chess.com accuracy, 196 positions | 50+ cp below | 29.7% | 31.5% |
| 249 positions with a 100+ cp advantage and a scored option worth at most 50 cp | Leave at most 50 cp | 15.79% | 16.95% |

On the 401 August Hikaru positions alone, weight on active ideas losing 50–149 cp went from 6.63% to 7.13%. Weight on unclear moves, simple checks, repeats and reversals in that band went from 3.61% to 3.46%. Brier score rose from 0.4997 to 0.5011. As in v46, four recorded moves were omitted. These are replay diagnostics with overlapping development data. They cannot establish a live win rate.

#### Full-game check

Use the Toby installation and the July and August 2025 Chess.com archives from the previous recipes. The following commands run both colors from the initial position with the same ten random seeds. Run from the repository root with the Python dependencies installed and TOBY_DIR exported. Use fresh output filenames.

```sh
baseline=$(mktemp -d)
git archive 8a1199270481111a107398e9947c54443b6e1af2 profiles bot | tar -xf - -C "$baseline"
PYTHONPATH="$baseline" python players/audit_bullet_games.py play v46.pgn
python -m players.audit_bullet_games play v47.pgn
python -m players.audit_bullet_games score v46.pgn v47.pgn --stockfish stockfish --archive july.json aug.json
```

The clocks use each simulated turn's requested think time. There is no network delay, premove, resignation or human opponent. Games continue to an outcome, a claimable draw or a 400-ply cap. Stockfish 15.1 scores the saved positions afterward at depth 9. The proxy averages the per-move exponential penalty for lost win probability. Its scale differs from Chess.com Game Review. Of 290 scored decisive archive games, 51 winners scored below 80. The matching percentile on a seeded sample of 80 decisive games was 88.89 on the proxy scale. This is a relative cutoff for comparing samples. It cannot convert an individual game's score into a Chess.com accuracy.

For seeds 4700–4709, v46 had nine decisive games and one draw. All ten v47 games were decisive. Each version had one winner below the reference cutoff, in the same opening. At depth 9, one v46 winner and two v47 winners recovered from a deficit of at least 150 cp. The sample shows that messy wins occur. It is too small to establish an increase in their frequency.

In v47 game four, 21.Qb6 walked into a rook fork. After 21...Rc6 Black would attack the queen on b6 and bishop on d6. Black instead took the bishop immediately, 21...Bxd6 22.Qxd6, and White won on move 35. A depth-16 comparison favored the fork by 372 cp. Replaying that position with the saved clocks increased the probability of the immediate capture from 22.4% to 30.7%.

### Revision 48 — stronger Tal rapid

Tal now gives more weight to the most convincing plans among reviewed moves. The adjustment keeps their total weight fixed and leaves speculative offers that already paid a material penalty alone. Immediate mates and supported forcing checks that mate against every reply get a separate boost. The second pass checks up to three legal evasions per check and skips wider lines. It also discounts moves that allow a mating net or a checking fork that wins a rook or queen after accounting for material already won and possible recaptures.

In sparse endings with two rooks and no queens, Tal checks whether a seemingly even rook trade lets a pawn through. The test requires every immediate recapture to allow an unstoppable push. A countercheck, competing promotion or way to cover the promotion square can refute the warning. These are short tactical tests. Tal still draws one move from the resulting distribution and can misjudge compensation.

A Tal preset request without a time control now defaults to rapid. Explicit bullet keeps v47. Both opening books, the fitted heads and Hikaru's selector are unchanged. The live service uses no Stockfish. Off-book Tal rapid replies report `gameplay=tal-rapid-1`, and health reports `tal_revision=48` separately from `bullet_revision=47`.

#### Replay and trade-offs

The comparison uses the 399 off-book Tal positions from 360 games in the v46 second sample above. Stockfish 15.1 scored the recorded move, the depth-10 first choice and moves with raw Toby probability of at least 0.2% together at depth 12 using MultiPV. Loss is relative to the highest score among these candidates. Unscored moves totalled 0.0084% of probability on average and contribute zero to measured loss. The figures below average probabilities across positions. They describe this replay, with some data reused from earlier calibration.

| Mean probability | v47 | v48 |
|---|---:|---:|
| Losing at least 50 cp | 18.32% | 14.01% |
| Losing at least 150 cp | 4.90% | 2.94% |
| Losing at least 300 cp | 1.34% | 0.78% |
| Playing the recorded move | 52.99% | 59.25% |
| Playing the highest scoring candidate | 49.15% | 54.36% |
| Playing the selector's own favorite | 62.89% | 75.95% |

The stronger preference has a cost. Brier score worsened from 0.4683 to 0.4951, and both versions omitted five recorded moves. All 1,201 Hikaru bullet distributions in the two replays were identical across releases.

In ten untimed rapid games against v47, five openings with colors swapped and seeds 4800–4804, the initial build scored 8/10. Game three exposed the rook trade. After the fix only that game reached an affected position. Replaying it with the original seed changed 73.Rb4 to 73.Rc1 and a loss to a win. Treat the resulting 9/10 as a regression check. The sample is small and includes the game that motivated a fix. It cannot establish Elo.

Run these checks from the repository root with the service dependencies installed.

```sh
python -m unittest \
  profiles.test_extension_play.Gameplay.test_tal_finds_mate_in_two_over_winning_a_rook \
  profiles.test_extension_play.Gameplay.test_tal_keeps_the_rook_to_stop_a_passer \
  profiles.test_extension_play.Gameplay.test_tal_keeps_recaptures_and_attacking_sacrifices
```

### Revision 49 — planned replies and practical alternatives

Extension 6.3.0 requests version 4 of `/premoves` for Tal rapid and Hikaru bullet. The original Hikaru-only v3 protocol remains the default for older clients. A plan uses one exact opposing move. The planner considers forced moves, captures on the previous landing square, short-clock pawn races, common repertoire moves, exposed pieces and forcing checks. It skips busy inference workers. The response is sampled once using the same player's opening or off-book distribution. After a match the extension reuses that response. A different move discards the plan. No browser move is executed automatically.

Before sampling an off-book move, both profiles can transfer some weight from the favorite to alternatives with a concrete idea. Candidates must have at least 2.5% support before the transfer and pass the existing immediate tactical checks. Tal favors attacks, forks, knight posts and pawn breaks. Hikaru favors prepared moves, forks, passers and defenses. Generic captures and quiet waiting moves receive no extra weight from this step. The total transfer is capped at 16% of the favorite's weight, or 8% when the favorite checks or captures, and fades out for clear favorites. Tal's rapid tactical review still runs afterward.

The comparison uses the same 399 Tal and 401 Hikaru decisions from the second v46 replay sample. The Tal scores use the v48 depth-12 candidates and the Hikaru scores use the v47 depth-8 method. Each row is a mean probability over positions of one profile. Compare releases within a row. The positions have been used for calibration.

| Measure | v48 | v49 |
|---|---:|---:|
| Tal favorite | 75.95% | 72.65% |
| Tal recorded move | 59.25% | 58.17% |
| Tal idea losing 50–149 cp | 5.47% | 6.17% |
| Tal any loss of 150+ cp | 2.94% | 3.36% |
| Hikaru favorite | 62.19% | 59.93% |
| Hikaru recorded move | 51.27% | 50.33% |
| Hikaru idea losing 50–149 cp | 8.88% | 9.34% |
| Hikaru any loss of 150+ cp | 6.90% | 7.30% |

The idea measure counts moves whose primary cue appears in that player's `PLAN_INTEREST`. The weight on other 50–149 cp losses fell from 5.60% to 5.40% for Tal and from 6.30% to 6.25% for Hikaru. All 800 turns kept exactly the same nonzero move support. These are replay measurements. They cannot establish subjective human likeness or a live rating. Stockfish is used only for offline evaluation.

### Revision 50 — rotating openings and numbered premoves

During the first eight plies, the two presets broaden the existing Gaby frequencies. For moves with at least 5% of the leading weight, replace the ratio to the favorite with that ratio raised to 0.60 for plies 0–3 and 0.80 for plies 4–7. If the browser supplies the previous move in the same position and there are at least two such alternatives including the favorite, choose among the other qualifying moves. Do not invent a move outside the book. Keep the original distribution for check evasions, positions whose book favorite captures, and positions after ply 7.

Extension 6.4.0 retains up to 128 actual opening decisions by profile and position on the local browser. It sends a move for the current position in opening_recent.now, or the relevant previous choices indexed by possible opponent UCI moves for projected replies. Both selection paths honor the previous choice. The predicted opponent trigger remains a forecast. A suggestion that the player ignores does not count. The hosted /players board tracks openings by move sequence for its normal bot requests. Browser storage must be available to persist choices across reloads.

The 6.4 and 6.5 clients checked numbered queues locally. At every level it generates all legal opponent moves from every remaining position and checks that the specified response is legal in every resulting position. It merges equivalent positions, including turn, castling rights, en passant and halfmove clock. A search cap of 1,800 opponent edges per queue stops the checker before an incomplete level. Automatic queues display only the verified prefix. A manual queue must pass in full. Red applies only while waiting, in displayed order, in an ongoing game. It expresses legality, not tactical soundness.

Automatic candidates include passed pawn pushes, king approaches in pawn and minor-piece endings, bringing the king up for mate, and shrinking a lone king’s space with a rook or queen. The automatic screen rejects immediate counterpromotions, captures of the mover, major or minor piece losses and mate in one. Users can request a specific legal queue with Queue. Save uses exact opposing replies instead. The extension draws arrows and never executes moves.

### Revision 51 — server-owned plans in 6.6.0

Version 5 of `POST /premoves` accepts the preset, clocks, position, observed history and early choices for that profile. The server uses the ordinary profile distribution on a projected reply. It tests a proposed red move against every legal reply, rejecting conflicts with the rotated Gaby repertoire. If a red move cannot be established, the service can return a white plan tied to the exact forecast. Calls from older clients still use their earlier protocol.

In endings with up to 14 pieces, the planner considers up to six high-weight profile moves per step, prioritizes mate in one and can carry an advanced pawn to promotion against a lone king. Each red step checks the full reply tree within a total budget of 1,800 opponent moves. Only after a pawn move or capture can positions merge, because repetition history has reset. Automatic screening covers immediate counterpromotions, mate, stalemate and loose material. It cannot guarantee the result of a game.

The same endpoint validates explicit queues and exact lines. Every server frame binds the displayed move to accepted FENs. The client can skip frames when a premove executes between browser updates. It never requests another choice for a matched frame. It has no move generator or offline planner. The normal /move policy and player calibration are unchanged.

Run these checks with the Python service dependencies, the installed Toby worker in `TOBY_DIR`, Playwright and Chromium available.

```sh
python tests/check_premove_tree.py
python -m unittest profiles.test_server_plans profiles.test_alter_egos
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium python tests/test_hiraku_userscript.py
python tests/test_play_bots_extension.py
```

### Revision 52 — availability and history recovery in 6.7.0

A missed board update can make the recorded trail inconsistent with the visible board. On instant Play Bots presets, the API can discard an inconsistent trail after validating the complete current position independently. It signals this with `history_reset`. The client then starts a new trail on that position. The service still rejects invalid boards and finished games. History-dependent decisions use only the verified portion after a reset.

Live Tal and Hikaru requests have priority for the shared Toby worker. A watchdog restarts an exited or unresponsive worker. During recovery the health endpoint reports HTTP 503 so Fly can route traffic to a healthy replica. Deployments use rolling updates. The deploy job reports aggregate response codes and error categories without request bodies or Move Keys.

The client distinguishes board validation errors, finished games, missing credentials and network failures. On a transient error it retries once if the board and settings still match. No browser move search or substitute planner is used.

### Revision 53 — independent live decisions in 6.8.0

Automatic previews use separate random draws and appear while waiting. A matching reply still triggers the normal `/move` decision with the latest clocks and history. Explicitly saved lines and manual queues stay locked. If a queued move is already played between repaints, the extension matches the resulting board to the remaining verified steps.

The extension sends prior FENs in `observed_positions` on each request. The server validates unique one- or two-ply links and replays the connected suffix. This works across replicas and avoids inferring moves from suggestions. Older clients can still send `history`. The two formats are mutually exclusive.

### Revision 54 — endgame queues in 6.9.0

The extension opts in with `plan_ahead`. The normal selector runs first. If its move leaves 14 pieces or fewer, the server returns the resulting FEN variants and the client requests the continuation immediately. It binds that response only to the same board, source position, successor, side, profile and mode. A different move discards the prepared response. Saved lines take priority.

Bullet and Rapid with at most 15 seconds showing use a server-side search for universal moves before speculative inference. The preview clock is independent of the model inputs. Starting at ply 40, a first-step check with an 8 ms target can accompany the live response. The separate planner checks up to six steps with a 1,800-reply budget. A timeout preserves completed steps only. The planning limits are cooperative, so scheduling and serialization can add time.

Every red step is tested after every legal opposing reply from the current set of positions. Terminal replies stop the queue. The service checks immediate material losses, mate threats, stalemates and opposing promotions. These checks do not prove a win. The live Tal and Hikaru selections use their existing models, probability weights and separate random draws.

### Revision 55 — speculative endgames in 6.10.0

The extension enables `speculative_endgames` for automatic previews by default. The API defaults to false for older clients. Red takes priority. If no universal move qualifies in an ending with at most 14 pieces, the service tests candidate moves across legal opponent replies. Each amber suggestion must work after at least half the replies, except for recaptures onto a currently friendly square. Every playable branch must pass the same immediate tactical and opening checks as a red suggestion. The first step must also have at least one branch where it cannot execute. An incomplete proof never qualifies.

The toolbar shows the count of playable replies over the total legal replies. The count includes terminal replies in the denominator. The matching play frame lists only positions where the move can execute. A pawn capture or push may carry up to two more verified pushes. The extension colors that entire sequence amber until the first move happens. A missed condition clears the plan. Normal turn selection and manually saved queues retain the previous behavior.

### Revision 56 — short tactics and time pressure

Tal and Hikaru give more weight to a check that forces mate on the following turn, a checking fork that wins a rook or queen, or a clear material gain. The check must have at most three legal replies and the follow-up must work against every reply. Material gains use a short exchange and counterplay check. The policy also reduces the chance of walking into immediate tactics when a credible defense exists. It can still miss long combinations, quiet winning moves and tactics outside the model's shortlist.

The new pass considers reviewed moves with at least 1% of the current probability. It keeps existing alternatives in the draw. The extra weight fades as the Bullet clock falls from 20 to 3 seconds. There is no target accuracy or quota of mistakes. Opening selection, premove planning and extension 6.10.0 are unchanged.

In a paired replay using the same model inputs, all move weights stayed identical in 1,182 of 1,188 Tal positions and 1,187 of 1,201 Hikaru positions outside the book. Mean probability assigned to the historical move went from 59.573% to 59.540% for Tal and from 49.828% to 49.843% for Hikaru. These figures measure agreement with the recorded moves. They do not measure playing strength.

The [21 comparisons](analysis/tactical-v56.csv) give probabilities for seven selected positions under three profile and clock settings. In the [two self-play games](analysis/tactical-v56.pgn), both sides used the same profile without live clock readings. Stockfish reviewed the completed games offline. Look for 32.Na5 in the Bullet game and 15.Nf5 in the Rapid game.

### Revision 57 — move selection audit

Three bonuses could reward the same quiet move. A knight move that looked like preparation could earn a style bonus, another boost in a Bullet scramble and a share of the favorite's weight. On the v56 Bullet replay, 17...Nf6 went from about 3% before adjustments to 12.48% after adjustment.

The style pass now limits the combined bonus for less popular quiet moves tagged as preparation, king pressure, development, rook placement or castling. Below 5% support it caps their weight at 1.65 times the input to that pass. The cap fades out by 10%. A marginal move onto a newly defended square needs a real contest for that square or a route opened by a previous move to count as preparation. Tactical checks, captures and defensive moves retain their own treatment. Later tactical and Rapid adjustments can still change final probabilities.

The previous mate review sometimes reduced the probability of obvious moves losing to mate while leaving rare moves that allowed the same mate untouched. When a plausible escape exists, the server now retests known mating replies against those remaining moves. It checks legality and checkmate again on each resulting board. It can still miss a different mating reply.

#### Replay results

[Move probabilities from the two v56 games](analysis/replay-v57.csv) cover 145 decisions outside the opening book, including forced replies. Each comparison uses the same history and model input for both versions. Total variation distance is half the sum of absolute differences in legal move probabilities.

| Bullet move | v56 | v57 |
| --- | ---: | ---: |
| 17...Nf6 | 12.48% | 5.86% |
| 26...Ng4 | 17.45% | 7.02% |
| 32.Na5 attacking the queen but overlooking a fork | 13.13% | 13.13% |
| 43.g4 allowing Rh2# | 3.81% | 0.33% |

In a separate replay of historical positions, the most likely move changed in 24 of 1,188 Tal positions and 47 of 1,201 Hikaru positions. The mean probability of the recorded move rose from 59.54% to 59.94% for Tal and from 49.84% to 50.68% for Hikaru. The probability of two independent draws choosing different moves averaged 34.43% then 33.30% for Tal and 49.32% then 48.13% for Hikaru. These are replay metrics. They cannot establish Elo or whether a human observer can identify a bot.

[Four comparison games](analysis/v57-v56.pgn) pair v56 and v57 with each color for both profiles. The openings were sampled independently. Bullet used estimated clocks. No external engine selected the moves.

Hikaru v57 won as White in 73 moves. The other three games ended when a threefold draw could be claimed, including by announcing a move. Games 2 and 3 ended with repeated queen checks. Game 4 ended in an opposite-colored bishop ending with a king and bishop shuttle. In a separate Stockfish 15.1 review at depth 14 with two principal variations, the top line scored level before the last move in each of the three draws. Four games are too few to estimate strength or draw rate.

### Revision 58 — calibration after model inference

The same Toby network and profile weights feed both releases. Tal Rapid had been sharpening the odds a second time even in quiet positions. For example, in the [historical replay](analysis/replay-v58.csv), Tal's recorded 14.Nf4 attacks d5 and e6. Its probability went from 12.11% to 23.18%. Castling still leads at 76.42%.

Tal now reduces that extra sharpening when a quiet move leads among several reviewed choices and no immediate danger was found. The very weak tail still falls off steeply. When in check or when a capture, promotion or check leads the reviewed pool, the previous rule remains. Hikaru sometimes had the opposite problem. Quiet secondary moves with less than half the favorite's starting weight now receive a smaller bonus, tapering back to the full bonus during a scramble. The new adjustment excludes direct threats, defensive moves, passed pawns, checks and captures. The opening book, clock inputs, premove planner and sampling method are unchanged.

Each replay compares the same off-book position, history, clock features and network output. The Brier score sums the squared probability error over all legal moves against the move played. Lower is better. The disagreement rate is the probability that two independent draws differ, averaged across positions.

| Profile | Positions | Mean leading probability | Mean probability of recorded move | Brier | Disagreement |
| --- | ---: | ---: | ---: | ---: | ---: |
| Tal Rapid | 1,188 | 74.38% → 68.77% | 59.94% → 57.27% | .46832 → .46093 | 33.30% → 39.36% |
| Hikaru Bullet | 1,201 | 61.10% → 62.44% | 50.68% → 51.21% | .50498 → .50317 | 48.13% → 47.26% |

The replay informed calibration. It cannot establish how human the games feel. Cached engine scores for a subset of 399 Tal and 401 Hikaru positions showed a trade-off. Estimated probability of losing at least 150 centipawns rose from 3.33% to 3.93% for Tal and fell from 7.04% to 6.93% for Hikaru. Less than 0.03% of probability mass per profile lacked scores. The engine played no role in move selection. The first 15 [tactical comparisons](analysis/probes-v58.csv) retained identical distributions across releases.

[Additional positions](analysis/validation-v58.csv) came from games excluded from the calibration replay. Tal's average Brier score went from .52733 to .51369 on 83 positions from 80 games. Only eight qualifying Hikaru positions from two other games remained. They are too few to assess generalization.

[Four comparison games](analysis/v58-v57.pgn) used the same network with independently sampled openings and both colors for each profile. Bullet used clock estimates. V58 drew two and lost two. These games do not establish strength. In game 3, Hikaru's 35...a5 allowed a dangerous passed pawn. Its probability fell from 19.10% to 12.83%. In game 4, Tal's 25.Qc1 defended the bishop on c2 but allowed ...c3. Its probability rose from 11.37% to 15.50%. The final 35.Qxb2 allowed mate in one and had the same 1.48% probability in both versions.

### Revision 59 — playing through a sacrifice

Both profiles previously discounted some attacks before the next move explained the material loss. The server now checks for a passed pawn reaching the seventh rank, a pawn recapture that attacks another piece near the king, a checking fork or skewer, and a rook continuing a chase against the same queen.

This applies to offers with at least 4% support entering the exchange check and estimated losses of two to five pawns. A costly reply taking a different piece disqualifies the offer. Each costly acceptance needs a continuation and the offer must avoid immediate mate. The model still marks it as risky. No engine score enters the decision.

After an actual acceptance, a second pass uses the two most recent moves to recover the plan. It can favor a reviewed continuation with at least 4% support if no move already holds 85%. This requires move history. A standalone FEN cannot show how the position arose.

[Four annotated historical excerpts](analysis/sacrifices-v59.pgn) show measured move probabilities using the original game history. The second probability in each line is conditional on the opponent accepting as recorded. For example, after Tal's 23.Ne4 dxe4 against Teschner, 24.Rac1 attacks the queen again. It became the leading choice at 43.73%, up from 29.61%. These are selected examples from the calibration data.

The [changed positions](analysis/replay-v59.csv) cover 8 of 2,389 off-book replays. The CSV lists the recorded move and the move gaining the most probability in each position, with one row when they coincide. All other distributions matched v58 exactly, as did the 15 tactical checks. This is a narrow correction. It does not evaluate every positional sacrifice or prove that a continuation wins.
