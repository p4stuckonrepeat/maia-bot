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

## Practice pacing and choices

The practice board uses the sampled turn time for both presets and subtracts
elapsed request time before waiting. With three seconds or less it adds no
wait. The extension still gets immediate bullet replies. On a fresh 10+0
clock Tal can spend up to 20 seconds on a complex decision. On 1+0 Caruana
can spend up to two seconds. Forced replies have shorter budgets.

Outside the existing opening adjustment, practice games discount the engine
penalty on the first 3.5 percentage points of win probability loss. This gives
the player network more influence among close candidates. The original cutoff
still applies. A quiet immediate retreat gets less weight if the piece is safe
and another plausible move scores similarly. This rule skips endgames with
12 or fewer pieces and positions where every candidate scores below 48%.
