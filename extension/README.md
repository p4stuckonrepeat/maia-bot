# Toby Alter Ego for Chrome and Edge

This build enables tactical continuity on Chess.com Play Bots for Tal and Hikaru. The server reconstructs recent threats, pressure near the king and passed pawns from verified board history. If a target escapes or a piece disappears, the old idea loses its bonus. A plan is a preference. It does not force the next move.

Bullet assumes 1+0. Both profiles send visible, color-labeled clocks. When a reading is missing, the model uses an estimate based on move number. Under time pressure the server gives more weight to immediate threats and short follow-ups. The browser does no chess analysis.

The 6.12.0 release included verified position and clock fixes in both clients. The server applies the tested core tactical and endgame safeguards to isolated practice; this Chromium package retains its existing additional plan features.

Version 6.13.0 (Chrome and Edge only) preserves prior observed positions when only the en passant field changes between a target square and a dash at the same ply. The server still verifies every legal transition; current position metadata is not altered. No model or gameplay policy changed. The 6.12.0 userscript stays unchanged.
