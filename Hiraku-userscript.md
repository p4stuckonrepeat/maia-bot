# Hiraku for iPhone Safari

Install [hiraku-ios.user.js](hiraku-ios.user.js) in Safari’s Userscripts
extension and disable older copies. Open Chess.com **Play Bots** in Safari,
not the Chess.com app or Play Online. Your existing Move Key stays in
the userscript manager’s private storage.

In **Settings → Premoves**, queue a move as coordinates, for example
`g1f3`:

- **Saved:** red marks your manual plan. A dashed red arrow is waiting or
  blocked; solid red means the move is legal now. ChessDS does not decide
  whether your saved move is ready.
- **Regular:** gray marks your tentative plan. It takes the profile color
  only after ChessDS still recommends it for the board after the bot’s
  actual reply. It stays dashed while the server checks. A busy server
  does not confirm or discard the plan.

Arrows never play moves for you.

## ChessDS playstyle

ChessDS supplies the eligible moves. After the opening, Tal and Hikaru
can weight those moves differently in Bullet and Rapid. If the cutoff
leaves one move, style cannot pick an alternative. The optional second
Maia model is not used by the default release. A style status in the
connection details means the server adjusted relative odds for that
position, not that the chosen move was proven to match the player.

## Turn sync and premove previews

Red stays a manual saved plan. A dashed **Premove idea** is a tentative
local preview on the bot's turn, not an instruction to play and not a
guarantee. If the planned move is still legal and ChessDS recommends it
after the actual reply, it turns solid. Otherwise it gives way to the
recommendation for the real position. Turn off automatic ideas in
**Settings → Premoves** to keep only manual queues.

During an ambiguous board animation the script waits for a verified
position rather than painting advice for the previous one. It does not
send a move request on the bot’s turn. No backend update is required.

## Legacy 5.1.0 userscript (not the iPhone build)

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

The move lookup uses one request to the existing five-root pipeline,
omitting the old session handicap fields, speculative preview, and
automatic retries. A busy response waits for an explicit retry or a
different position. This is a front-end change: the existing Fly
backend still includes Stockfish. Neither its deployment nor actual
live-game or device latency is changed by installing this file.

The local Stockfish-free models and solo CLI remain separate on this branch;
they don't replace the live Fly process. See the [practice README](profiles/README.md)
for that option.

Verification: JavaScript syntax check and a Chromium test with a mock
computer board and server response. Checked both profiles, private-key
headers without real credentials, saved move after an actual reply, one
request on busy, and no panel/API activity on a live route. No production
credential or live move was tested.
