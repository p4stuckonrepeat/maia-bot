# Tal v4 standalone opponent API

A player starts a new standard chess game against a fixed historical-style opponent and can play either color. This API has no arbitrary FEN/move-advice endpoint, third-party game integration, live overlay, or experiment switch. The release policy is the unmodified ChessDS DSC-150M v1 checkpoint with its native history, and the full played game is kept in SQLite and replayed for each turn. The model uses the native history window in its official encoding, not an unrestricted learned whole-game memory. No generated move is accepted unless legal; a completed human move plus reply saves as one transaction, so retry or server restart cannot persist half a turn.

## Start

```sh
docker build -t tal-v4-standalone .
export TAL_CREATION_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker run --rm -p 127.0.0.1:8080:8080 -e TAL_CREATION_TOKEN \
  -v tal-v4-data:/data --name tal-v4 tal-v4-standalone
```

Build inputs fetch the exact official model/config and dependencies from pinned sources. Every server startup re-verifies both SHA-256 values, checks architecture/checkpoint tensors using a strict loader, and completes a legal inference before opening the HTTP listener. The mapped weights are not quantized or modified. Keep one replica/worker per SQLite volume. Settings: `PORT` (default 8080), `TAL_HOST`, `TAL_DB=/data/tal.sqlite3`, `TAL_ASSETS=/opt/tal/assets`, `TAL_THREADS=1`, `TAL_MAX_GAMES=1000`, `TAL_TTL_DAYS=14`, and required `TAL_CREATION_TOKEN` (a secret 32–128 URL-safe characters). `/data` can start root-owned; the container bootstrap changes only its ownership, drops to UID/GID 10001, and execs the server (use `RAILWAY_RUN_UID=0` only if Railway needs it for mounted volume initialization). Keep forward DNS/TLS and request timeouts at the platform proxy. Don't put either bearer in URL, static pages, or logs.

## HTTP

| Request | Authorization | JSON body |
| --- | --- | --- |
| `GET /healthz` | none | |
| `GET /readyz` | none | |
| `GET /v1/model` | none | |
| `POST /v1/games` | creation bearer | `{"human_color":"white"}` or `"black"` |
| `GET /v1/games/{id}` | that game's bearer | |
| `POST /v1/games/{id}/moves` | that game's bearer | `{"revision":0,"move":"e2e4"}` |
| `POST /v1/games/{id}/resign` | that game's bearer | `{"revision":1}` |

POST uses `Content-Type: application/json`. Creation returns 201 with `id`, a one-time display of `game_token`, and current state. Authorization is `Authorization: Bearer <token>`. If playing Black, the initial opponent move is in `history`; when a human move is accepted the response also has the committed `opponent_move` or null if the human move ends the game. Use `revision` from the last state; for 409 stale mutation, fetch current status before retry. Responses show game FEN, complete UCI play history, and available human legal moves; they reveal no suggestions or probabilities. Automatic draws and checkmate are recognized, and a 512-ply service limit is recorded separately as a draw; claimable draws are not an interactive option. 422 means illegal move; 429 means creation/capacity guard; 503 means retry later. Expired games are hidden and purged on creation. Deleting the volume deletes games.

One concurrent model inference, at most 24 in-flight connections, 2 KiB JSON, active-game cap and inactivity retention, creation burst 4 then one per five seconds; set platform ingress limits independently if public. Anonymous players cannot create games. The protected smoke test (not in the production image) can be run with verified local files: `python smoke.py --assets /path/to/tal_assets`.

## Attribution

Unmodified DSC-150M v1 weights: [Albert W. Hamood / ChessDS](https://huggingface.co/ChessDS/DSC-150M), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). [ChessDS inference code](https://github.com/ChessDS/chessds-dsc/tree/229ef4291c38c088a9fd3a410e4c0e926a20cea1) and its chess dependency are GPL-3.0-or-later; their installed distributions include license notices. This is a research historical-style opponent, not an official ChessDS or Tal product.

Browser clients: see [the API contract and examples](API.md), also available as JSON from /docs.
