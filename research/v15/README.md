# Tal v15

V15 adds a small preference among close choices from the existing Tal policy.
The training archive's event-labeled Blitz and Rapid samples contain about 74%
quiet moves, and the motif audit found that its comparator already checked and
forked slightly more often than Tal. The preference therefore rewards
development, king safety, and coordinated threats. A check or sacrifice alone
earns no bonus. The previous whole-sequence personalization candidate did not
meet its development gate, so v15 reuses the established model and book.

- Bullet favors development, filters sparse book entries, and ranks emergency
  moves by lightweight chess features before applying the tactical guard.
- Blitz gives initiative the largest influence among near ties.
- Rapid and Classical require a completed search score for each candidate and
  progressively narrower score gaps. A coordinated threat is a geometric
  signal, so a changed leader gets a fresh check for immediate counter-mate.
- Forced and proved wins retain priority in all four modes. The userscript
  shows a conditional follow-up only for a named reply, and labels a premove
  only when every legal opponent reply leads to the same prepared move.
  V15.1 also imports backend guides from proved mates or a forced opponent
  reply. The main move still uses a single Bullet model forward.

Historical references: [event-labeled mode reference](../v11/event-mode-reference.md),
[motif audit](../../tal/motifs-report.md), [prior sequence experiment](../v14/README.md),
and [Tal PGN snapshot](../v11/assets/README.md). These samples do not establish
historical Bullet behavior or a gain in playing strength or individual fidelity.

The public [userscript](../../extensions/tal-v15.user.js) is a template. Set the
private key in a local copy. The Railway service uses the existing
`Dockerfile.v13` build and reports `15.1.0` from `/readyz` and `/health`.
