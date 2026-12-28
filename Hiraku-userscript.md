# Toby Alter Ego 6.3.0

Tal Rapid and Hikaru Bullet use Gaby openings and Toby 2.1. From move 11, outside the opening book, a small neural network adjusts the distribution using the selected player's historical decisions.

## Tampermonkey

Update the existing Hiraku script with hiraku.user.js. Refresh the Play Bots tab. Your existing Move Key stays in userscript manager storage. For a fresh install, enter your Move Key under Settings → Connection.

## Chrome or Edge

For an existing unpacked installation, replace the files in the same folder and click Reload on the extension card. Refresh the Play Bots tab. For a fresh install, extract the Chrome ZIP. In chrome://extensions or edge://extensions enable Developer mode, select Load unpacked and select the folder containing manifest.json. Enter your Move Key in the extension popup. Disable any other copy.

## Play Bots

Open https://www.chess.com/play/computer and select Rapid → Tal or Bullet → Hikaru. If orientation is ambiguous, set your side in Settings. Play moves manually.

- **Solid red** marks a saved premove, a response to the computer's only legal move, or a plan whose condition has been met. Wait for your turn. The board position and legality are checked again.
- **Dashed white** shows what to play only if the computer makes the move in the toolbar. After the exact reply it turns red. A different reply clears the plan and requests a fresh suggestion. Ordinary suggestions retain Tal's peach and Hikaru's mint colors.
- **Settings → Plan replies** enables automatic planning for Tal Rapid and Hikaru Bullet. The server considers one specific reply at a time, including opening lines, exchanges, forcing checks, loose pieces and pawn races. A busy server can skip planning. Tap a preview or press Escape to cancel.
- **Settings → Saved move** takes priority and works without a key. Save one premove such as `g1f3` or a line of up to six of your moves with exact opponent moves between them. Start with the side to move and finish with your move. Add a promotion letter if needed, as in `e7e8q`. A different move by either side clears the rest.
- **Try it in under a minute.** As White on the starting board, save `e2e4 c7c5 g1f3`. Red shows e4 and dashed white shows Nf3. After you play e4, wait for c5. If Black plays c5, Nf3 turns red. If Black plays e5, the white arrow disappears. A new recommendation may independently be Nf3.
- Positions, available history, selected profile, both visible Bullet clocks when identifiable, and the Move Key go to https://maia-bot.fly.dev for computer practice only. No key is included.

## Hosted practice

On https://maia-bot.fly.dev/practice you play White against Hikaru. Drag or tap to move. While he thinks, queue up to three moves. Backspace removes the last one. Each move must still be legal after the reply. A failed move cancels the rest. Premoves promote to a queen. Use Clear premoves, Escape, or right-click to cancel.

Choose either side or player at https://maia-bot.fly.dev/players. This board accepts one pending human premove each turn.

Based on Gaby © Yosha Iglesias, gaby.tribychess.org. Part A is CC BY-SA 4.0. Part B and rating libraries are CC BY-NC 4.0. These noncommercial profiles use Part B and rating data. See https://github.com/p4stuckonrepeat/maia-bot/blob/two-profile-calibration/players/ALTER-EGO.md for sources and terms.
