# maia-bot

The config-driven Tal Lichess bot loads `maia3-79m` with `tal-79m.pt` from `config-tal.yml` through `bot.engine.Maia`. The separate v11 research API uses its existing DSC-150M loader. Neither model was changed.

See [Tal engine-removal audit](research/v11/TAL-ENGINE-REMOVAL.md) for scope, Bullet isolation limits, and the two distinct search paths.

## Start / stop
- **Start:** Actions → *Run bot* → Run workflow (mode `play`, hours up to 5.5).
- **Stop:** open the running workflow → *Cancel workflow run*.
- **Test without going online:** same, with mode `check`.

## Settings
Edit `config.yml` (Elo, temperature, accepted time controls, rated/casual, bots/humans).

## Status
- [x] Maia-3 plays challenges on Lichess
- [ ] Opening repertoire
- [ ] Stockfish blunder guard
- [ ] Dashboard and accuracy statistics

License: AGPL-3.0 (same as Maia-3).
