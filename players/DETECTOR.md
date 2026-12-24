# Player replay and detector

This release compares the previous pacing build with candidate changes. See analysis/tal.txt and analysis/caruana.txt for the per-feature numbers. The first block is the previous version. Features are human then bot. The "gap_sd" column measures bot minus human in pooled standard deviations. The opening signatures and overall loss summaries follow in human then bot order. Higher classifier AUC means easier separation in the predicted direction.

## Scope

We used the original game-hash split from prep.py, taking 60 Tal games in archive order (early career bias) and 55 one-minute Caruana games. See EVALUATION.md for public sources and archive order. Both sides of a pair receive the same board after each human continuation. Bot responses are alternatives to the recorded player's moves. The next board follows the real game. This measures decisions under controlled conditions and misses autonomous strategy over multiple moves. In particular, three-move opening signatures count each side's first three decisions in replay, not necessarily a coherent alternate line. No new Elo match or raw network accuracy benchmark was run.

The detector trains logistic regression with standardized game-level features and five grouped folds. The bot replay and original game always stay together. The test games were excluded from network fitting according to the supplied hash rule. We used the results for model selection, so these are exploratory estimates. No independent post-selection test. Opening diversity and terminal audit are separate diagnostics. Timing features apply only to bullet. Tal's PGN Mentor archive contains zero clock tags. Historical Chess Videos has footage of Tal–Balashov, Moscow 1988, 30 minutes (https://www.youtube.com/watch?v=Bq7xPf2pwIw). We could not verify a usable set of per-move readings. Tal still uses proxy timing.

After initial screening, we rescored all variants with one common reference. On one in three decisions after the first move, Stockfish 18 gets 6000 nodes unrestricted and 6000 per distinct played move, clearing search history between calls. Winning probability loss uses the existing Lichess transform. "All" weights positions equally. Phase means weight games equally. Opening is the first 20 plies. Endgames thereafter have at most 12 pieces. Blunder types split losses of 10 or more percentage points by capture versus noncapture. Hard positions exceed one nat of policy entropy. Pressure means under 15 seconds in bullet.

Attack means increasing the number of attacked squares around the opposing king. Offer means a legal recapture of a piece worth at least two pawns more than what was taken. Sacrifice further requires losing at least two pawns in an optional exchange on that square up to six recaptures deep. Neither estimates intent or compensation. Reverse means returning the just-moved piece to its previous square on its next turn. No excess endgame reversals appeared, so no blanket penalty was added. The policy networks, numerical safeguards and top-six budget remain intact.

Caruana's recorded losses included 11 resignations. A replay ending after the opponent moves misses that final decision. Use analysis/endpoints.txt (game hash, old signal, new signal) instead of the in-play signal count. In 67 training-split resignations the median evaluation was -550 cp. We chose a more conservative -700 cp with both clocks above five seconds, a low candidate estimate and two unrestricted checks at 8000 and 24000 nodes. The existing confirmed-mate rule remains. Concessions can still give up recoverable positions. Tal has no reliable termination labels.

## Reproduction

Use requirements.txt plus scikit-learn 1.8.0. See EVALUATION.md for archive paths. Use src/detect_replay.py NAME ARCHIVES to emit one JSON row per decision on stdout per version. Pass the resulting files to src/paired_judge.py NAME BASE CANDIDATE -- ARCHIVES and redirect stdout. Run src/paired_report.py NAME PAIRED_FILE ARCHIVES for the detector. An experimental forced-move cap was discarded. Paired reporting uses the original uncapped time for identical forced moves (same RNG stream). Terminal positions are evaluated separately by src/end_test.py ARCHIVES. Runtime does not depend on scikit-learn.

## Selection logic

The classifier's largest standardized initial gaps were Tal's excess captures and Caruana's shortage of quiet errors. The cutoffs use policy entropy in nats. From 1 to 2 nats the engine weight tapers linearly to its configured fraction. Caruana also flattens log policy weights by up to 12% in the final quarter of the clock. His timing model adds a small delay to uncertain, non-forced decisions. Optional capture weights apply after ply 19 only where a surviving noncapture is within two points of the best estimated win chance. Checks, promotions, recaptures and evasions are exempt. No move outside the surviving pool is injected. Constants are exploratory tuning decisions, not measurements of the players.

A trial that capped single-legal-move delays at 0.5 seconds made bullet forced decisions too fast (0.309 versus a human 0.399 seconds). We removed it. All 23 forced positions reproduced the previous draws clipped at the proposed cap, allowing the reported uncapped values to be paired exactly. The final estimator uses the original forced-move timing feature.

Run src/test_behavior.py for exchange and resignation tests. Use src/test_board.py for the Linux Chromium smoke test. The 95% intervals resample paired game predictions, holding fitted fold models fixed. They exclude refit and settings-selection uncertainty. The game sample is small. A lower AUC on this replay is not proof that playing strength is unchanged or that the bots are indistinguishable from humans.

## Results and limitations

Tal variants 0–3 are the pacing release, optional capture/uncertainty adjustment, beta 32 with stronger optional capture adjustment, and the shipped version adding bonuses for increased king-zone coverage and prospective sacrifices within six winning-probability points of the strongest candidate. Caruana variants 0–1 are pacing and shipped. Preliminary unpaired figures use a different judge cache and lack exchange labels. Use only the paired reports for comparisons.

|Metric|Human|Previous|Shipped|
|---|---:|---:|---:|
|Tal detector AUC|—|.619|.558|
|Tal capture %|22.04|24.71|23.58|
|Tal attack %|12.14|12.18|11.97|
|Tal exchange sacrifice %|1.84|1.46|1.48|
|Tal winning probability loss, pp|1.479|1.113|1.140|
|Caruana detector AUC|—|.544|.521|
|Caruana loss, pp|2.356|1.981|2.062|
|Caruana pressure loss, pp|3.251|2.165|2.358|
|Caruana endgame loss, pp|2.181|1.649|2.139|

Sampled move agreement decreased from 58.79% to 58.35% for Tal and 49.05% to 48.89% for Caruana. These are sampled decisions, not network top-move accuracy. Tal opening loss moved farther below the human value and opening variety increased from 31 to 33 signatures against 23. Caruana's pressure time rose to .583 seconds from .538 against .540. His revised resignation rule matched only one of eleven held-out final positions. No evidence yet of maintained playing Elo. Sessions with both sides generating their own histories remain important.
