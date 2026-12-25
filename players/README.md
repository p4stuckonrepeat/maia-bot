# Tal and Caruana practice networks

Unofficial fan project. The networks and opening books are for computer practice.
The base network and encoding derive from Leela Chess Zero. The runtime uses
python-chess for chess rules and ONNX Runtime for player predictions.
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

Each player samples legal moves from their network and personal opening book.
Outside the book, style adjustments apply to candidates with at least a quarter
of the leading move's probability. Tal favors attacks and sacrifices. Caruana
favors pawn plans, with less influence as the clock runs down. Both players
use recent moves to identify threats and follow up on their own attacks.

The service runs without a UCI engine. Score-based resignations are disabled.
The practice board can offer a draw in a repeated endgame with matching material.
The API returns uses_stockfish=false and search_calls=0 for the presets.
The calibration reports describe historical builds and use frozen fixtures.
