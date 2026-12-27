# Caruana Bullet 5.11.0

Caruana Bullet retries a busy move request once if the same position is still on screen. Changing turns cancels the retry.

Install one version. Disable any older copy before reloading the computer board.

## Chrome or Edge

1. Extract the Chrome ZIP. Keep the folder containing manifest.json.
2. Open chrome://extensions or edge://extensions and enable Developer mode.
3. Choose Load unpacked and select that folder.
4. Open Caruana Bullet from the extensions menu, enter your existing Move Key and save it.
5. Open [Play Bots](https://www.chess.com/play/computer) or reload the tab. In the board toolbar, choose Bullet and Caruana, then turn on Smart premoves. If the board cannot identify your color, choose White or Black in settings.

## Tampermonkey

Update your existing Hiraku script with hiraku.user.js, or paste Copy-Paste.txt into a new script and save. Use Settings → Connection on the board to enter your existing Move Key. Select Bullet → Caruana and enable Smart premoves. Previous settings are respected.

## Consecutive replies

Smart premoves can prepare two replies in one request. With seven pieces or fewer, or ten seconds or less on a visible clock identified as yours, the server can prepare up to three. Without a readable clock the piece count still applies.

A ×3 label means a branch continues for up to three of your moves, including the current arrow. Hover over the suggestion to see the prepared continuations. Make each move yourself. The next arrow depends on both your move and the computer's response. If either differs from the prepared branches, the script requests a fresh suggestion. Pinning a preview keeps its conditional follow-ups available. The Saved move text field still accepts a single move or trigger pair.

## Conditional arrows

- In endgames, Winning endgame marks a verified conversion. Promotion shows the piece explicitly. For example, c7 → c8=R means promote to a rook. A queen can sometimes stalemate.

- Dashed means the server prepared a reply for one specific computer move. The caption shows the trigger and reason. Use › to cycle available lines.
- For example, after 1.e4 c5 2.Nf3 d6 3.d4, **If c5d4 · Recapture** with f3 → d4 means the knight can recapture if Black takes on d4.
- Tap the dashed suggestion to pin that line in red. Tap again to cancel. A different opponent move cancels the pin.
- A solid prepared arrow appears only after the matching move and legal board are confirmed. Make the move manually. If there is no clear premove, the client waits for the actual position. A connection error never produces a guessed reply.
- Saved move is an optional manual note. You can enter a move pair such as c5d4 f3d4. It does not generate a suggestion.

Both clients run only on Chess.com Play Bots. They send board position, available move history, selected profile and Move Key to https://maia-bot.fly.dev for practice suggestions. The extension stores its key separately from Tampermonkey. No key is included. Forget the key in the popup or disconnect in the toolbar and refresh open tabs to clear active copies.
