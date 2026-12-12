# Tal sacrifice fidelity

| Split | Positions | Exact Tal / base | Different sacrifice Tal / base | Either Tal / base |
|---|---:|---:|---:|---:|
| All | 100 | 37 / 23 | 5 / 6 | 42 / 29 |
| Reconstructed validation | 21 | 5 / 3 | 1 / 2 | 6 / 5 |
| Reconstructed training | 79 | 32 / 20 | 4 / 4 | 36 / 24 |
| Also loses material in the engine line (overlapping subset) | 71 | 27 / 17 | 3 / 6 | 30 / 23 |

The exact gain was 14 percentage points (paired bootstrap 95% interval 6 to 22). On validation the exact gain was 9.52 pp (0 to 23.81). Validation games were available to the original checkpoint selection procedure. The checkpoint was resumed and has no immutable split manifest. Neither slice is a clean independent test. Freeze this panel as a regression check and exclude all 100 source games and transpositions from future fitting. Do not select training examples or hyperparameters using individual panel misses.

## Reproduction

Use Python 3.12, CPU Torch 2.8.0, chess 1.11.2, Maia3 commit 1e13597c42d4858b7cfd7cfdae01e297263364b2 and Debian Stockfish 17.1. From repository root with the dependencies in profiles/requirements.txt installed, download [Tal](https://github.com/p4stuckonrepeat/maia-bot/releases/download/tal-model/tal-79m.pt) and [base](https://huggingface.co/UofTCSSLab/Maia3-79M/resolve/a107d6ceb7b298cb04ae1da4edffe2939858b894/maia3-79m.pt) outside the repository. Set STOCKFISH if the executable is outside /usr/games.

```sh
python fidelity_test_tal.py --checkpoint /tmp/tal-79m.pt --base /tmp/base.pt --workers 4 --out result.json
```

Replace --checkpoint with another compatible full 79M state dict. To regenerate the panel separately add `--mine /tmp/Tal.zip --panel /tmp/panel.json` using [PGN Mentor](https://www.pgnmentor.com/players/Tal.zip). The archive hash is pinned. The frozen panel is preferable for future comparisons. Results contain both checkpoint hashes, panel hash, exact choices, alternative lines, Stockfish scores and paired intervals. The baseline was repeated with four and six workers and all 100 paired predictions and labels agreed.

## Protocol

1. Reconstruct the seed-1 game split from tal/train.py. There are 2,430 games, including 243 validation games, and 78,346 training decisions. Prioritize validation positions absent from training by four-field FEN. Shuffle each pool with seed 3301 and use at most one position per game. No neural predictions enter selection.
2. Count the net material balance decrease from before Tal's move through the opponent's recorded capture and again after Tal's next move. Require at least 100 cp at both points using 100/300/300/500/900. This includes indirect offers and does not establish intent. 75 examples cost one pawn. Only 40 involve immediate capture on the destination square.
3. Use fresh single-thread depth-14 searches, unrestricted and restricted to Tal's move. Require finite scores, at least 40 cp loss and an absolute evaluation of at least −30 cp for Tal, following config-tal.yml brilliant.min_eval_cp. A playable evaluation is a proxy for justification. It does not show that sacrificing caused a win.
4. Predict the highest legal logit once per model using FP32 CPU, the recorded history and 2600/2600 conditioning. No opening book, style reranking, search veto, or random sampling. Positive temperature does not change argmax.
5. Exact matches count only as exact. For other moves require the same material test on that move's depth-14 continuation and the same −30 cp floor. An alternative may be engine-best. Historical replies exist only for the actual move. To check sensitivity, 71 of the actual moves also meet the material rule under the engine's reply.
6. Resample paired decisions 10,000 times with one game per row. The intervals measure panel sampling variability only. They do not correct training overlap, model selection or archive bias.
