# maia-bot

A human-like Lichess bot powered by [Maia-3](https://github.com/CSSLab/maia3) (79M model).

## Chess.com Play Bots extension

[Download Chrome or Edge 6.12.0](https://raw.githubusercontent.com/p4stuckonrepeat/maia-bot/two-profile-calibration/downloads/Toby-Alter-Ego-6.12.0-Chrome.zip) · [Server style revision 2 and examples](extension/STYLE-2.md)

The extension displays server-generated Tal and Hikaru suggestions on Play Bots. Existing installations receive server-side selection changes automatically; update to 6.12.0 for the corrected clock and board metadata inputs.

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
