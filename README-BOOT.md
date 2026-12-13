# Codespace auto-boot (demo on port 8081)

After this commit is present on branch `two-profile-calibration`, **opening (or rebuilding) the Codespace** automatically starts the chess-hiraku demo.

## What you will see

1. Codespace finishes starting.
2. The terminal runs `scripts/boot.sh` (via `postStartCommand`).
3. Output roughly:
   - `=== Codespace boot: chess-hiraku demo ===`
   - `git pull` (or skip if clean)
   - Either `Image chess-hiraku already present` **or** a full Docker build via `scripts/setup.sh`
   - Then the usual `scripts/go.sh` output: container start, polling, then **`READY`** plus the `/health` JSON and the public URL.

## How long to wait

| Situation | Approximate time until `READY` |
|-----------|--------------------------------|
| Image already built (second+ open) | 1–3 minutes |
| First open / no local image | 15–20 minutes (Docker build dominates) |

After `READY` appears:

- Open the **Ports** tab.
- Confirm port **8081** is listed and set to **Public** (boot tries to do this automatically; if not, change visibility manually).
- Use the printed URL:  
  `https://${CODESPACE_NAME}-8081.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}`

## Manual stop / status (optional)

```bash
bash scripts/stop.sh
bash scripts/status.sh
```

No other commands are required for the demo to come up.
