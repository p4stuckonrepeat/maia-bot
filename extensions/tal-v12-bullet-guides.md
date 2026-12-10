Tal v12 client 12.0.3 — Bullet guides

Only ONE arrow is shown at a time.
Neutral + Play: the current move suggestion.
Red + Premove: a premove suggestion; stays red after the opponent moves.
Dashed blue + If [reply]: your prepared move, conditional on that opponent reply. Wait.
Green + Ready: the exact expected reply arrived and the prepared move is legal. You can play it.
Different reply, mode, game or history: discard the old preparation.

Example: you play e4. A blue Nf3 arrow labeled If e5 means prepare Nf3 only if Black plays e5. If Black plays e5, Nf3 becomes green. If Black plays c5, discard the blue plan and get a new suggestion.

Red is conservative: the same local fast reply must be legal and recommended after every enumerated legal opponent reply. This does not guarantee strategic safety. Preparations currently use local book/forced/mate replies, so some positions have no preview.

Arrows do not execute or queue moves. Green means verified and legal, not a guaranteed best move.

INSTALL: Unzip in Files. Disable older Tal scripts in Userscripts. Put Tal-v12.user.js in its configured folder and reload Safari. Keep only this Tal script enabled. Your API configuration is included privately; do not share this ZIP.

Nine guide-state tests passed. Actual iPhone rendering remains unverified. Backend and neural move policy unchanged by this client update.

Display speed update: Bullet fallback polling is 100 ms (previously 600 ms); other modes retain a 600 ms throttle. Board observers still queue direct updates. Unchanged arrows reuse the existing SVG instead of repeatedly rebuilding it. This reduces unnecessary redraws and fallback waiting, not neural computation time; browser throttling may delay timers.

Verification: nine guide tests; 23 other client checks passed, two legacy-v11-only checks intentionally skipped on v12. The complete 16-check v11 client suite also passed with its original client build. Legal move/book audit: 1,224 positions. Model, book, backend search and Hikaru code remain unchanged. The shared JavaScript test harness accepts both timer forms and checks the correct version-specific label. No production Hikaru/shared move policy was edited.
