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

Practice treats engine scores within 2.5 percentage points of the best
candidate as tied before filtering. The penalty increases gradually to its
full value at eight points. When a comparable alternative exists, the bot
skips immediately undoing a quiet move with an unattacked piece. It keeps
tactical retreats and exempts positions with 12 or fewer pieces or a best
candidate below 48%. The bundled computer-practice userscript supplies up
to seven observed plies and resets history after a gap or game change.

### Caruana bullet plans

For non-book practice at up to 120 seconds, Caruana uses the pawn structure
to carry goals across turns. It favors advancing or supporting advanced passed
pawns and adding pressure to already attacked pawns lacking pawn protection.
The adjustment redistributes probability only among close quiet moves. It
does not run another search, store game state, or change Tal. It switches off
in check, below 35% estimated best win probability, below a quarter of the
starting clock, or at five seconds or less. This is a positional heuristic,
not a search for a forced continuation.
