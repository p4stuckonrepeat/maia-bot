# Toby Alter Ego 6.12.0

Tal Rapid and Hikaru Bullet use Gaby openings and Toby 2.1. From move 11, outside the opening book, a small neural network adjusts the distribution using the selected player's historical decisions.

## Tampermonkey

Update the existing Hiraku script with hiraku.user.js. Refresh the Play Bots tab. Your existing Move Key stays in userscript manager storage. For a fresh install, enter your Move Key under Settings → Connection.

## Chrome or Edge

For an existing unpacked installation, replace the files in the same folder and click Reload on the extension card. Refresh the Play Bots tab. For a fresh install, extract the Chrome ZIP. In chrome://extensions or edge://extensions enable Developer mode, select Load unpacked and select the folder containing manifest.json. Enter your Move Key in the extension popup. Disable any other copy.

## Play Bots

Open https://www.chess.com/play/computer and select Rapid → Tal or Bullet → Hikaru. If orientation is ambiguous, set your side in Settings. Play moves manually.

- **Red means you can premove against every legal reply.** Follow the numbered arrows in order. Each later step assumes you played the earlier steps. This checks legality, not whether the move wins. The game must still be running.
- **Amber means a speculative endgame premove.** It may cancel. “Risk · 9/10 replies” means the move is playable after nine of the ten legal opposing replies. The opponent can still choose the tenth. “Retake” means it needs a capture on the indicated square. These counts describe the position and do not predict your opponent’s choice.
- **Numbered amber arrows** follow the same pawn for up to three steps. Every step depends on the first move executing. Once it does, a verified continuation can appear in red.
- **Settings → Speculative → Hide** turns off amber while keeping red and white. Show is the default for both players. Speculation only applies to automatic plans in endgames with 14 or fewer pieces. It never relaxes the checks for a manual queue.
- **Dashed white** applies only after the opposing move shown in the toolbar.
- **Settings → Plan replies** is on by default for both players. The server chooses and checks every premove. The browser displays the plan and never substitutes a move if the service is unavailable.
- **On your turn**, Tal (peach) or Hikaru (mint) makes a fresh choice from the actual position and history. It can differ from the automatic preview even when the expected reply arrives. Following a numbered queue keeps the remaining arrows available on the opponent’s turn. Save or Queue a line yourself to keep its moves fixed. Tap a displayed plan or press Escape to cancel.
- **Faster endgames.** With 14 or fewer pieces after the suggested move, the extension asks the server for the next queue while you consider the move. Play it and the matching arrows can appear immediately. Play something else and the extension requests a new plan for the actual position.
- **Bullet and low clocks.** In Bullet, or with 15 seconds or less showing on your clock, the server checks practical moves such as pawn runs, captures and king activity first. After 40 half-moves it can include a first red or amber arrow with the normal response. The rest of the queue can arrive later. The first arrow stays fixed.
- **Limits.** Up to six moves can be queued. A move conflicting with a recorded book response cannot be red. Checks, promotions and captures can rule out every universal move. When no red move qualifies, look for an amber premove or a dashed white plan. Wait for the exact trigger before following white.
- **Settings → Saved move → Queue** checks up to six of your moves against every possible reply. Include your current move first if it is your turn. For example, enter `a5a6 a6a7 a7a8q`. Promotion letters are required. If the checker cannot finish or a move can be stopped, shorten the queue. A manual queue is never silently shortened.
- **Save** is for exact lines with both sides, such as `e2e4 c7c5 g1f3` as White. Any deviation clears the rest. A single move saved while waiting must pass the same check as Queue. Tap the toolbar move or press Escape to cancel.
- **Quick test.** On a starting board as White, save `e2e4 c7c5 g1f3`. The current e4 is in your profile color. The Nf3 follow-up is white. After e4 c5, Nf3 uses your profile color. After a different reply the plan disappears.
- **Openings.** The browser remembers actual early moves for each profile and position. The service rotates between credible recorded alternatives while preserving tactical captures, check evasions and single-choice lines. The extension stores up to 128 early choices locally and sends the selected profile’s early choices during opening planning, along with the board position, observed history, profile, your visible clock for previews, both available visible clocks and Move Key to https://maia-bot.fly.dev for computer practice. Manual lines are also sent to this server for verification. No key is included.

[See the speculative promotion example](https://raw.githubusercontent.com/p4stuckonrepeat/maia-bot/two-profile-calibration/extension/speculative.png) · [See a five-premove example](https://raw.githubusercontent.com/p4stuckonrepeat/maia-bot/two-profile-calibration/extension/premoves.png)

## Connection and recovery

Version 6.12.0 sends up to 600 previous board positions from the current game. The server replays legal moves, including a missed board update when only one sequence fits. If the gap is larger or ambiguous, the server uses the verifiable portion after the gap. If board metadata is absent and a missed update cannot be verified, the client waits rather than inventing castling or en passant rights. Move requests can start during the Settings connection check. A temporary network or service error gets one retry while the position is unchanged. Check board (422) means the position was rejected. Check key (401) means the saved Move Key was rejected. Tap the toolbar to retry after correcting the issue.

## Hosted practice

On https://maia-bot.fly.dev/practice you play White against Hikaru. Drag or tap to move. While he thinks, queue up to three moves. Backspace removes the last one. Each move must still be legal after the reply. A failed move cancels the rest. Premoves promote to a queen. Use Clear premoves, Escape, or right-click to cancel.

Choose either side or player at https://maia-bot.fly.dev/players. This board accepts one pending human premove each turn.

Based on Gaby © Yosha Iglesias, gaby.tribychess.org. Part A is CC BY-SA 4.0. Part B and rating libraries are CC BY-NC 4.0. These noncommercial profiles use Part B and rating data. See https://github.com/p4stuckonrepeat/maia-bot/blob/two-profile-calibration/players/ALTER-EGO.md for sources and terms.
