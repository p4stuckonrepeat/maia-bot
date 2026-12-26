# Play Bots 5.7.0

Open `hiraku.user.js` in Tampermonkey and update your existing copy.
Disable any duplicates. Open Chess.com **Play Bots**, choose **Bullet →
Caruana** and turn **Smart premoves** on. If prompted, use your existing
Move Key under **Settings → Connection**. Your saved Off setting is respected.

The userscript only draws suggestions on the computer practice page.
You make each move manually.

- Preparation starts while you consider the current suggestion. The script
  sends the projected position and recent moves to the Fly.io practice API.
  Playing a different move discards that projection.
- A dashed arrow marked **If c7c5** applies after the computer plays c7c5.
  Tap **1/3 ›** to cycle through the available lines. Tap the dashed suggestion
  to save just that line in red. Tap again to cancel.
- A matching reply shows a solid **Prepared** arrow. If the computer replies
  before preparation finishes or chooses an uncovered move, the script asks
  for a fresh suggestion. Some positions have no clear premove.
- Under **Saved move**, enter a pair like `c5d4 f3d4` or a single move like
  `g1f3` for any reply that leaves it legal. Saves last one turn.

## Standalone practice board

The Fly.io Caruana board supports actual queued moves without a userscript.
Select a piece during the bot's turn to see possible destinations. Queue
one move by clicking or dragging. Escape, right-click or the Cancel button
clears it. A premove plays only when legal, with automatic queen promotion.
The clock stops when you submit your move for validation.
