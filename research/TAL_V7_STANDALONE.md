# Standalone deployment recipe for the retained reference

This is documentation, not a deployment. The final research branch does
not change an existing service or ship a new model API. Use the fixed
opponent service in the repository root with unmodified ChessDS 150M
and native default decoding, unless a separately validated reference is
later selected.

## Verified artifacts

- [ChessDS author/model card](https://huggingface.co/ChessDS/DSC-150M/tree/v1)
  (weights licensed CC BY 4.0, attribute the author).
- Model: dsc-150m-v1.safetensors, 603,663,000 bytes,
  SHA-256 66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24.
- Config: dsc-150m-v1.json, SHA-256
  6916d0ed2b33a4f41c71e704bd23f3ebd6676759d70d5e3b009a6a39d3315e42.
- The unchanged asset loader checks both digests and verifies the config's
  weights digest. The server architecture check is strict and performs
  one startup inference before listening. The Dockerfile pins CPU Torch
  and the inference source. Preserve attribution and inference license
  notices when distributing an image.

## Isolated local startup

From the exact report commit (not the deployed v6 branch), build an image
and choose a new process, port, token and SQLite volume. The host bind below
is loopback only. Store secrets in a local secret manager or an environment
file readable only by the owner; never commit them or paste them in logs.

```sh
docker build -t tal-v7-reference .
export TAL_CREATION_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker run --rm --name tal-v7-reference -p 127.0.0.1:8089:8080 \
  -e TAL_CREATION_TOKEN -v tal-v7-reference-data:/data tal-v7-reference
curl --fail-with-body http://127.0.0.1:8089/readyz
curl --fail-with-body -X POST http://127.0.0.1:8089/v1/games \
  -H "Authorization: Bearer ${TAL_CREATION_TOKEN}" \
  -H 'Content-Type: application/json' --data '{"human_color":"black"}'
```

See the [original API contract](../README.md) for all methods and errors.
Game creation gives a game ID and a separate bearer for that game. The
first Tal move is present in history when the human plays Black. Next
moves use that game bearer and the latest revision:

```text
POST /v1/games/{game_id}/moves
Authorization: Bearer <game_token>
Content-Type: application/json

{"revision":0,"move":"...legal human UCI move..."}
```

Read the returned board, history and revision after each turn. The server
validates moves; GET game state only supports your own game bearer. A stale
revision returns 409 and requires re-fetching the state. There is no
arbitrary FEN or ongoing third-party-game advice endpoint.

## Operational checks for a new service only

- CPU footprint: about 604 MB of FP32 weights before framework and scratch
  memory; provision at least 2 GB RAM as a conservative starting point,
  then measure cold start, local P50/P95 and memory under your load.
  This is a capacity recommendation, not a measured SLA. One replica
  per SQLite volume and no horizontal database sharing. Keep storage
  permissions aligned with the Docker bootstrap.
- Run the protected smoke test with verified local files, exercise both
  colors and a full game, then read the same process via TLS ingress from
  outside its host if you choose to expose it. Rate-limit ingress and
  preserve token confidentiality. A 404 for an unsupported route or a
  browser GET on POST-only creation is not evidence the model failed.
- Use an independently owned service and domain. Do not edit v6's
  environment, routes, volume, rollout policy, or tunnels. Ephemeral
  tunnels aren't a persistent hosting strategy. Backup the isolated
  volume and verify API responses before claiming it is available.
- Roll back by taking only the new instance off its isolated ingress
  and restoring the last known image/volume pair. Preserve receipts
  and checkpoint digest. Never replace the baseline with an unvalidated
  research checkpoint.
