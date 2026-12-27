# Toby Alter Ego 6.2.0

Tal Rapid and Hikaru Bullet use Gaby openings and Toby 2.1. From move 11, outside the opening book, a small neural network adjusts the distribution using the selected player's historical decisions.

## Tampermonkey

Update the existing Hiraku script with hiraku.user.js. Refresh the Play Bots tab. Your existing Move Key stays in userscript manager storage. For a fresh install, enter your Move Key under Settings → Connection.

## Chrome or Edge

Extract the Chrome ZIP. In chrome://extensions or edge://extensions enable Developer mode, select Load unpacked and select the folder containing manifest.json. Enter your Move Key in the extension popup. Disable any other copy.

## Play Bots

Open https://www.chess.com/play/computer and select Rapid → Tal or Bullet → Hikaru. If orientation is ambiguous, set your side in Settings. Play moves manually.

- **Bullet prep** asks the server about one specific continuation when there is a possible exchange, forced reply or short-clock pawn race. A dashed arrow is conditional. Wait for the solid arrow before playing. Tap the preview or press Escape to cancel. Disable it in Settings → Bullet prep.
- **Saved move** takes priority. Enter a single move like `g1f3` or a line of up to three of your moves, including exact opponent moves between them. Start with the side to move and finish with your move. For example, as Black before the game starts, save `e2e4 c7c5 g1f3 d7d6`. A deviation clears the rest.
- Positions, available history, selected profile, both visible Bullet clocks when identifiable, and the Move Key go to https://maia-bot.fly.dev for computer practice only. No key is included.

## Hosted practice

On https://maia-bot.fly.dev/practice you play White against Hikaru. Drag or tap to move. While he thinks, queue up to three moves. Backspace removes the last one. Each move must still be legal after the reply. A failed move cancels the rest. Premoves promote to a queen. Use Clear premoves, Escape, or right-click to cancel.

Choose either side or player at https://maia-bot.fly.dev/players. This board accepts one pending human premove each turn.

Based on Gaby © Yosha Iglesias, gaby.tribychess.org. Part A is CC BY-SA 4.0. Part B and rating libraries are CC BY-NC 4.0. These noncommercial profiles use Part B and rating data. See https://github.com/p4stuckonrepeat/maia-bot/blob/two-profile-calibration/players/ALTER-EGO.md for sources and terms.
