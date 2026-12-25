# Tal and Caruana practice networks

Unofficial fan project. The networks and opening books are for computer practice.
Tal and the legacy Caruana policy derive from Leela Chess Zero. Caruana Bullet uses its own network trained from scratch. The runtime uses
python-chess for chess rules and ONNX Runtime for player predictions.
The original training games came from the Chess.com public API and PGN Mentor.
No training games or desktop launchers are included.

The installed Play Bots extension uses the legacy identifiers tal and hiraku.
The default presets load Tal and Caruana respectively. The API reports the player in player, the model relative to its policy directory in backend_model, and the architecture in policy_family. Explicit difficulty and session
requests keep their existing backend. No new rating claims are made.

## Practice pacing and choices

The practice board uses the sampled turn time for both presets and subtracts
elapsed request time before waiting. With three seconds or less it adds no
wait. The extension still gets immediate bullet replies. On a fresh 10+0
clock Tal can spend up to 20 seconds on a complex decision. On 1+0 Caruana
can spend up to two seconds. Forced replies have shorter budgets.

Caruana Bullet scores every legal move with a [dedicated network](BULLET.md).
It blends in Caruana’s opening frequencies and uses the bundled Caruana
policy and value heads to review alternatives and likely replies. Tal continues to use
the original network, personal opening book and style adjustments.

The service runs without a UCI engine. Score-based resignations are disabled.
The practice board can offer a draw in a repeated endgame with matching material.
The API returns uses_stockfish=false and search_calls=0 for the presets.
The calibration reports describe historical builds and use frozen fixtures.
