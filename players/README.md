# Tal and Caruana practice networks

Unofficial fan project. The networks and opening books are for computer practice.
The base network and encoding derive from Leela Chess Zero. The runtime uses
python-chess and Stockfish (GPL-3.0). The image installs Stockfish separately.
The original training games came from the Chess.com public API and PGN Mentor.
No training games or desktop launchers are included.

The installed Play Bots extension uses the legacy identifiers tal and hiraku.
The default presets load Tal and Caruana respectively. The API reports the actual
network in backend_model and the player in player. Explicit difficulty and session
requests keep their existing backend. No new rating claims are made.
