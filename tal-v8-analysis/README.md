# Tal v8 analysis service

Separate from the existing Maia-3 Lichess bot and its opening books. This folder contains a snapshot of the Railway Function source for standalone chess study and permitted practice, not live move assistance against other players.

The function downloads the Tal PGN archive from PGN Mentor and indexes positions where Tal was the player to move. It prioritizes legal recorded continuations by frequency. When no recorded move matches, a lightweight tactical search provides an explicitly labeled ENGINE fallback, not an authentic Tal move.

## Runtime

Deploy `index.tsx` as a Railway Function (Bun). The Railway runtime resolves its versioned chess.js import. The service listens on the supplied PORT. The hosted service's `/health` endpoint reports archive loading status, games parsed and positions indexed; successful deployment alone does not establish that the book loaded.

The existing Railway Function is managed separately; this GitHub snapshot does not automatically redeploy it. No credentials or PGN data are committed here. Existing Lichess configuration, workflows and Tal training files are unchanged.
