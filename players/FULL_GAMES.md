# Complete-game comparison

The new classifier uses full games instead of individual alternatives on recorded boards. Each row below compares 24 bot games with 24 archive games selected by the original test hash and matching player color, taking the first unused eligible game of each color in archive order. These data have been used in earlier development. Six grouped folds keep each matched pair together. The detector is standardized logistic regression on check, capture, pawn and immediate reversal rates, length, draw and resignation indicators, plus bullet timing and flag features. A lower accuracy near 50% is consistent with guessing. A fooled classifier does not prove a person would be fooled.

| Build | Accuracy | AUC | Match points /24 | Sampled move match | Large errors | Mean loss, pp |
|---|---:|---:|---:|---:|---:|---:|
| Tal baseline |85.4%|.880|19.5|58.35%|7/726|1.140|
| Tal mate finish, retained |85.4%|.882|19.5|58.35%|7/726|1.140|
| Tal additional conversion preference, reverted |85.4%|.920|22.5|58.35%|7/726|1.140|
| Caruana baseline |60.4%|.715|9.5|48.89%|32/837|2.062|
| Caruana timing, retained |52.1%|.462|10|48.89%|32/837|2.062|

The strength check uses Stockfish 18 with UCI_LimitStrength, UCI_Elo 2860 or 2555 and 5000 nodes per move. The bot uses simulated clocks and a 50 ms execution floor. The engine gets a synthetic clock and does not resign or accept offers. This favors long games and decisive endings. These small matches cannot establish unchanged Elo. Fresh matches can vary because limited Stockfish is stochastic. Tal's mate-only run replays the baseline to the first changed move, necessarily checkmate, preserving all prior decisions. Sampled move match and errors use the separate fixed-clock replay from DETECTOR.md. Timing alone leaves choices unchanged at fixed clocks. Tal had no changed decisions on those 2293 positions. Large error means losing at least ten percentage points of winning chances. The additional Tal trial was separately replayed and rescored. No model retraining.

Tal gave check on 14.09% of moves versus 5.51% in the human games, yet on identical historical middlegame positions the gap was only 7.36% versus 6.89%. Finishing immediate mates shortened two wins. Further bias toward safe progress instead of successive checks raised checks to 14.89% and worsened AUC, so it was removed. Tal's clock records are missing, and non-mate losses are only a resignation proxy. Draw results are observable, offers are not.

Caruana's long thinks (over 3 seconds) went from 4.01% to 2.24%, against 2.48% in the archive. The new delay curve compresses the upper tail from move 11, more strongly below a quarter clock. The mean game median went from 689 ms to 753 ms against 710 ms. Flags stayed at 4/24. Opponent variation can explain part of the detector change.

See analysis/full/results.txt for all features. To rerun on included records install requirements.txt and scikit-learn and run python src/game_detector.py caruana analysis/full/caruana-1.jsonl from the project root (or tal with tal-1). Versions 0, 1 and 2 mean baseline, retained and rejected. For fresh matches use python src/full_games.py NAME 24 with Stockfish installed. Run src/test_practice_rules.py and src/test_full_games.py for the regression checks.
