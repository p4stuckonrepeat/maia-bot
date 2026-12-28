# Toby Alter Ego 6.5.0

Tal Rapid and Hikaru Bullet use Gaby openings and Toby 2.1. From move 11, outside the opening book, a small neural network adjusts the distribution using the selected player's historical decisions.

## Tampermonkey

Update the existing Hiraku script with hiraku.user.js. Refresh the Play Bots tab. Your existing Move Key stays in userscript manager storage. For a fresh install, enter your Move Key under Settings → Connection.

## Chrome or Edge

For an existing unpacked installation, replace the files in the same folder and click Reload on the extension card. Refresh the Play Bots tab. For a fresh install, extract the Chrome ZIP. In chrome://extensions or edge://extensions enable Developer mode, select Load unpacked and select the folder containing manifest.json. Enter your Move Key in the extension popup. Disable any other copy.

## Play Bots

Open https://www.chess.com/play/computer and select Rapid → Tal or Bullet → Hikaru. If orientation is ambiguous, set your side in Settings. Play moves manually.

- **Red means you can premove against every legal reply.** Follow the numbered arrows in order. Each later step assumes you played the earlier steps. This checks legality, not whether the move wins. The game must still be running.
- **Dashed white** is an exact plan. Wait for the opposing move in the toolbar. On your turn, the move appears in Tal’s peach or Hikaru’s mint. Red never means confirmation.
- **Settings → Plan replies** is on by default. Local hints work for either player in both modes. With more than 14 pieces, look for a single red move such as development, castling or a central pawn push. With 14 or fewer, the planner tries up to six moves, including captures, king approaches, pawn races and mating barriers. If a reply could break a step, the red sequence stops before it.
- **Optional hints** refresh as the position changes. If you wait, your profile can choose a different move on your turn. Explicit queues, pawn races and mating ladders carry over. When one red arrow and a dashed white arrow appear together, the white move is an alternative for the indicated reply. It is not the next step after red.
- **Settings → Saved move → Queue** checks up to six of your moves against every possible reply. Include your current move first if it is your turn. For example, enter `a5a6 a6a7 a7a8q`. Promotion letters are required. If the checker cannot finish or a move can be stopped, shorten the queue. A manual queue is never silently shortened.
- **Save** is for exact lines with both sides, such as `e2e4 c7c5 g1f3` as White. Any deviation clears the rest. A single move saved while waiting must pass the same check as Queue. Tap the toolbar move or press Escape to cancel.
- **Quick test.** On a starting board as White, save `e2e4 c7c5 g1f3`. The current e4 is in your profile color. The Nf3 follow-up is white. After e4 c5, Nf3 uses your profile color. After a different reply the plan disappears.
- **Openings.** The browser remembers actual early moves for each profile and position. The service rotates between credible recorded alternatives while preserving tactical captures, check evasions and single-choice lines. The extension stores up to 128 early choices locally and sends only relevant moves along with the board position, observed history, profile, available bullet clocks and Move Key to https://maia-bot.fly.dev for computer practice. No key is included.

[See a five-premove example](https://raw.githubusercontent.com/p4stuckonrepeat/maia-bot/two-profile-calibration/extension/premoves.png)

## Hosted practice

On https://maia-bot.fly.dev/practice you play White against Hikaru. Drag or tap to move. While he thinks, queue up to three moves. Backspace removes the last one. Each move must still be legal after the reply. A failed move cancels the rest. Premoves promote to a queen. Use Clear premoves, Escape, or right-click to cancel.

Choose either side or player at https://maia-bot.fly.dev/players. This board accepts one pending human premove each turn.

Based on Gaby © Yosha Iglesias, gaby.tribychess.org. Part A is CC BY-SA 4.0. Part B and rating libraries are CC BY-NC 4.0. These noncommercial profiles use Part B and rating data. See https://github.com/p4stuckonrepeat/maia-bot/blob/two-profile-calibration/players/ALTER-EGO.md for sources and terms.
