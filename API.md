# Tal v4 standalone game API

Use the active preview's HTTPS base URL. `GET /` lists the service links; `GET /readyz` checks readiness, `GET /healthz` checks liveness, `GET /v1/model` identifies the pinned model, and `GET /docs` (alias `/openapi.json`) returns the OpenAPI 3.1 contract. These routes need no token.

| Method and path | Bearer token | JSON request | Success |
| --- | --- | --- | --- |
| `POST /v1/games` | Preview creation token | `{"human_color":"white"}` or `{"human_color":"black"}` | `201`, game state plus `game_token` |
| `GET /v1/games/{id}` | That game's `game_token` | None | `200`, game state |
| `POST /v1/games/{id}/moves` | That game's `game_token` | `{"revision":0,"move":"e2e4"}` (use the actual revision) | `200`, game state plus `opponent_move` |
| `POST /v1/games/{id}/resign` | That game's `game_token` | `{"revision":1}` (use the actual revision) | `200`, finished game state |

Use `Authorization: Bearer <token>` on game requests and `Content-Type: application/json` on POST. Body properties in the table are required; do not send extra fields. Game IDs are the 32-character strings returned as `id`; the game token is only returned at creation. Use UCI for moves, including a lowercase promotion suffix when needed (e.g. `e7e8q`). Choosing Black means Tal moves first; find its move in the first entry of `history`. `POST /analyze` accepts only `{"game_id":"<id>"}` with that game's bearer token after the game is finished. Returns retrospective move, capture, check, castling and promotion counts per side, result, history and final FEN. Active games return 409, invalid bodies 400 and unknown games or incorrect tokens 404. GET returns 405. No arbitrary FEN submission, position recommendations or live move analysis is supported.

A game state contains exactly these fields:

- `id`: game ID; `human_color` and `turn`: `"white"` or `"black"`.
- `revision`: nonnegative integer for optimistic concurrency. Mutations need the most recently returned value; on `409 state_changed`, GET the state before trying again.
- `status`: `"active"` or `"finished"`.
- `result`: `null` while active; otherwise `"1-0"`, `"0-1"` or `"1/2-1/2"`. `reason` is null while active and a string when the game ends, such as `"checkmate"` or `"resigned"`.
- `fen`: complete board position after all the moves. `history`: array of every played UCI move. `legal_moves`: array of available UCI moves for the human's turn, or an empty array when none are offered.
- On creation only: `game_token`. On a move response only: `opponent_move`, the UCI reply, or null if the human move ended the game.

Errors are JSON objects such as `{"error":"creation_token_required"}` (401), `{"error":"not_found"}` (404), `{"error":"state_changed"}` (409), or `{"error":"illegal_move"}` (422). Malformed payloads return 400, invalid content types 415, traffic limits 429 and temporary inference or storage contention 503. Cloudflare outage responses are generated upstream and need not be JSON.

## Browser requests

The service accepts explicit bearer headers from any origin, with no cookies or credentialed CORS. Standard `OPTIONS` browser preflights allow `Authorization` and `Content-Type` for the supported routes. Use `credentials: "omit"` (do not use `mode: "no-cors"`). Do not embed either key in a public static page or share it in a URL.

```js
const response = await fetch(BASE + "/v1/games", {
  method: "POST",
  credentials: "omit",
  headers: {
    "Authorization": "Bearer " + creationToken,
    "Content-Type": "application/json"
  },
  body: JSON.stringify({human_color: "white"})
});
const game = await response.json();
if (!response.ok) throw new Error(game.error || String(response.status));
// POST /v1/games/${game.id}/moves with game.game_token and game.revision.
```

A GitHub Actions Quick Tunnel is only a preview. The URL, preview creation token, and game state expire when that job stops. An old preview's token does not work on a new one.
