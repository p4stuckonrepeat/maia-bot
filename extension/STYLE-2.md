# Server style revision 2 for Chrome and Edge

[Download 6.11.0](https://raw.githubusercontent.com/p4stuckonrepeat/maia-bot/two-profile-calibration/downloads/Toby-Alter-Ego-6.11.0-Chrome.zip) · [Server health](https://maia-bot.fly.dev/health) · [Nine historical examples](style-2-examples.pgn)

The existing 6.11.0 Play Bots extension receives this update automatically on new requests. The server reports `chrome_style_revision` 2. Tal and Hikaru still use v59 as the base and `chrome-ideas-1` as the request protocol. The website, standalone userscript and older extensions keep their original selection behavior. The browser sends the board, history, settings and clock readings and displays the response. It has no move-selection model or offline substitute.

## What changed

**Tal.** The exchange check could identify a sacrifice with a continuation after every costly capture, but the next stage excluded all moves marked as material risks. Revision 2 lets a supported offer compete with an ordinary favorite. It retains the material penalty, checks for immediate counterplay and gives a verified sacrifice priority over generic king pressure. The server also recognizes lines opened for another attacker, pawn breaks against the king's shelter and attacks on a nearby defender. A single check earns no bonus by itself.

**Hikaru.** A defensive move gains weight when it removes the threat and creates one in return. The server also recognizes supported threats against a rook or queen, attacking rook entries on the seventh rank and supported passed pawns with room to advance. Hikaru can make the same sacrifices as Tal with a smaller preference.

**1+0.** Both profiles use visible clocks, estimating missing readings from Hikaru's clock data. The time adjustment starts below 25 seconds. At 10 seconds or less only the last preparation receives the memory bonus. In the scramble Hikaru gives more weight to an immediate counterthreat or a supported passer. Both reduce the extra preference for speculative material investments by up to 35%. The change leaves the opening books, premove deadlines and queue rules in place.

## Comparison with the first 6.11.0 server

On each historical turn the replay held the model input, history, player, time and starting probabilities fixed. The same positions with the extension disabled reproduced all 2,389 previous distributions exactly. The new adjustment skips moves with zero support, check evasions, positions with six pieces or fewer and decisions already changed by tactical focus.

| Replay | Positions changed | Mean probability of the historical move before | After |
|---|---:|---:|---:|
| Tal Rapid | 74 of 1,188 | 57.02% | 56.92% |
| Hikaru Bullet | 104 of 1,201 | 51.02% | 50.96% |

In the three Tal positions where a supported material offer gained weight, all three offers were historical moves. Their mean probability rose from 26.65% to 38.56%. The sample is small and selected by the rule. In the 399 Tal and 401 Hikaru positions with engine reviews, probability on scored moves at least 150 centipawns below the highest recorded score rose from 4.06% to 4.10% for Tal and 7.03% to 7.13% for Hikaru. No engine score enters the live selector. These comparisons do not measure win rate or game accuracy.

[All 207 moves gaining weight](style-2-replay.csv) are listed as fractions. Several moves can gain in one position. Blank reference losses indicate missing scores. The before column uses the first 6.11.0 server, so the first release's [original replay](CALIBRATION-6.11.0.md) uses a different baseline.

## Same positions, same clocks

The [paired bullet comparison](style-2-bullet.csv) runs the server's Toby model for seven historical turns with both profiles, setting both clocks to 45, 12 and 3 seconds. Each comparison reuses the same model prediction for both revisions. These are synthetic clock readings. Tal's historical games have no reliable bullet clock labels.

| Historical move | Seconds per side | Tal before → after | Hikaru before → after |
|---|---:|---:|---:|
| 23.Ne4 against Teschner | 45 | 21.4% → 30.6% | 18.7% → 26.6% |
| 23.Ne4 against Teschner | 3 | 14.7% → 21.8% | 11.2% → 14.1% |
| 11.Nd5 against rezamahdavi2008 | 45 | 45.6% → 45.6% | 47.6% → 59.2% |
| 47.b6 against Arash_Tahbaz | 3 | 15.1% → 15.1% | 34.6% → 41.7% |

The adjustments are conditional. For example, Tal's 34.Qxh6+ against Korchnoi gained weight in the Rapid replay and stayed unchanged at all three tested Bullet clocks.

[Server code](../profiles/extension_intent.py) · [Regression tests](../profiles/test_extension_play.py) · [Deployment checks](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/52766446802)
