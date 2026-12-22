# maia-bot

A human-like Lichess bot powered by [Maia-3](https://github.com/CSSLab/maia3) (79M model).

## Start / stop
- **Start:** Actions → *Run bot* → Run workflow (mode `play`, hours up to 5.5).
- **Stop:** open the running workflow → *Cancel workflow run*.
- **Test without going online:** same, with mode `check`.

## Settings
Edit `config.yml` (Elo, temperature, accepted time controls, rated/casual, bots/humans).

The [human-play study](docs/human-play.md) covers the experimental timing,
session and quality settings, their evidence limits, and offline verification.

## Status
- [x] Maia-3 plays challenges on Lichess
- [ ] Opening repertoire
- [x] Stockfish quality filter
- [ ] Dashboard and accuracy statistics

License: AGPL-3.0 (same as Maia-3).
