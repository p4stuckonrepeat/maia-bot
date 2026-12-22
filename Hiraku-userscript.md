# Hiraku userscript 5.2.0

This revision keeps Hiraku's floating controls and the existing
`https://maia-bot.fly.dev` API. It is scoped to the Chess.com **Play Bots**
computer page, not live, rated, or multiplayer games. It draws arrows;
it does not play moves on the site.

1. Disable the older Hiraku userscript, then install `hiraku.user.js` in
   your userscript manager.
2. Open **Play Bots**, open Hiraku's settings, and enter your existing
   Move Key under **Connection**. The public file never contains the
   secret. Supported managers remember it in their private storage.
3. Pick Tal or Hikaru. Rapid and Bullet remember their profile separately.
   Confirm your side in settings if the board does not expose orientation.
4. Save an optional UCI move such as `g1f3` in **Saved move**. After
   the actual reply, Hiraku shows the saved arrow only if it is legal.
   It remains saved until cleared or changed. You still play it manually.

In Hikaru Bullet a dashed arrow appears during the computer's turn. The
local preview ranks moves by how many replies leave them legal. A saved
move takes precedence when possible. After any reply the panel can display
a legal alternative immediately while the actual book or ChessDS answer
loads. A preview is a heuristic and can change. Game-over positions have
no premove. The panel only draws arrows on Play Bots.

Both modes send their time control and request instant book lookup. The
player's own archive takes priority. Uncovered positions through the first
24 plies can use the [Lichess CC0 opening tables](https://github.com/lichess-org/chess-openings/tree/48a8c0e733facfdc9a3723fe882e51ec28014074).
The compact response skips inference and simulated waits. Off-book rapid
moves use the normal thinking model.
