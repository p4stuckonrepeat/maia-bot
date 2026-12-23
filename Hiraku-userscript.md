# Hiraku userscript 5.3.0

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
4. In Hikaru Bullet, tap the move in the floating panel to confirm a
   **dashed gray preview**. You can also enter a move such as `g1f3` in
   **Settings → Saved move** for either profile.

A **solid red arrow** marks your saved premove. Tap the move again to
cancel. The save lasts for one turn. After any computer reply, a legal
save stays red for you to play manually. An illegal save expires. Any
replacement preview needs its own confirmation.

Hikaru Bullet ranks previews by how many replies leave them legal.
A dashed preview can change while the server checks the actual position.
A solid profile-colored arrow shows the server's recommendation.

Both modes send their time control and request instant book lookup. The
player's own archive takes priority. Uncovered positions through the first
24 plies can use the [Lichess CC0 opening tables](https://github.com/lichess-org/chess-openings/tree/48a8c0e733facfdc9a3723fe882e51ec28014074).
The compact response skips inference and simulated waits. Off-book rapid
moves use the normal thinking model.
