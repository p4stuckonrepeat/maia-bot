# Toby Alter Ego 6.0.0

This practice client uses Mikhail Tal (1958, Rapid) and Hikaru Nakamura (2015, Bullet). Gaby supplies each player's openings. Toby 2.1 chooses moves after the repertoire ends. The number shown for each player in the documentation is a model input, not a measured playing strength.

## Tampermonkey

Update the existing Hiraku script with hiraku.user.js. Refresh the Play Bots tab. Your existing Move Key stays in userscript manager storage. For a fresh install, enter your Move Key under Settings → Connection.

## Chrome or Edge

Extract the Chrome ZIP. In chrome://extensions or edge://extensions enable Developer mode, select Load unpacked and select the folder containing manifest.json. Enter your Move Key in the extension popup. Disable any other copy.

## Play

Open https://www.chess.com/play/computer and select Rapid → Tal or Bullet → Hikaru. If orientation is ambiguous, set your side in Settings. Gaby and Toby 2.1 identify where each move came from. Play moves manually. Saved move is an optional manual note. No automatic reply chains are generated.

The client sends the position, available move history, selected profile and Move Key to https://maia-bot.fly.dev for computer practice only. No key is included.

Based on Gaby © Yosha Iglesias, gaby.tribychess.org. Part A is CC BY-SA 4.0. Part B and rating libraries are CC BY-NC 4.0. These noncommercial profiles use Part B and rating data. See https://github.com/p4stuckonrepeat/maia-bot/blob/two-profile-calibration/players/ALTER-EGO.md for sources and terms.
