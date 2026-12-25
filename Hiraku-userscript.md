# Play Bots 5.6.0

Install or update `hiraku.user.js` in Tampermonkey. Disable any duplicate
copies. Open Chess.com **Play Bots** and enter your existing Move Key
under **Settings → Connection** if prompted. The script runs only on
the computer practice page and draws suggestions. You play each move.

Choose **Bullet → Caruana** and turn **Smart premoves** on. Fresh installs
enable this for Caruana Bullet. The script respects a previously saved Off
setting. Check your color if orientation detection is unavailable.

While the computer thinks, the script sends the position and recent moves
to the same Fly.io server using your existing key. It can prepare up to
three conditional responses. A dashed arrow marked **If c7c5** applies
only after that move. Hover over the suggestion to see the other lines.
If one matches, a solid **Prepared** arrow appears without waiting for
another request. When no line matches, the script requests a fresh move.
A fast opponent may reply before preparation finishes.

Tap a dashed suggestion to save just that line in red. Tap again to cancel.
You can also enter a pair like `c5d4 f3d4` under **Saved move**, or a single
move like `g1f3` if you want to keep it after any legal reply. Saves last
one turn. Other profiles retain the earlier opening and recapture previews.
