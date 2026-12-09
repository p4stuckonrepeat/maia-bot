# Expanded archival development corpus (offline)

**All expansion rows are development only.** This score-only audit never
opens the earlier 230-game reserve, the previously frozen qualification
PGN, or qualification oracle judgments. The earlier guard replays on the
authorized PGN Mentor source, intercepting PGN output in memory only. It
compares both original cohort digests with the pinned aggregate manifest
and immediately reduces the private reconstructed membership to exclusion
sets. No old qualification games, positions, individual game IDs, or
labels are written to the public branch.

At the game level, exclusion is by canonical game ID, normalized site/year
(including other events at that site/year), and shared 24-ply opening prefix.
Previously registered development games and independent v6 fixture IDs
are excluded game-wide. At the position level an immutable mask excludes
exact same-board anchors using first-four-field FEN with legal en passant
and no move clocks. Transposed move orders therefore do not evade the mask.
All games share at least the starting position, so filtering whole games
on *any* shared FEN would discard the archive. Full legal scores remain a
local source for causal prefixes; no blocked row may become a training or
adjudication **anchor**.

**Private sidecar required:** its ordered `development` entries match the
PGN and contain `id`, `origin`, `outcome`, and zero-based
`blocked_plies`. Match by canonical side-prefixed SHA-256 game ID and
skip a blocked ply before feature extraction, model scoring, or tactical
label/target building. Sidecar and PGN hashes are pinned by the aggregate
manifest. Neither the sidecar nor raw PGN is published. Historical W/D/L
is used only for fixed deterministic sampling order; losses receive 2×
priority while all outcomes remain in the corpus. It is not a policy
feature or a human intent label.

## Measured resulting scope

| Measure | Count |
|---|---:|
| Verified legal completed development games, 1952–92 | 932 |
| Normalized event groups / site-year groups | 133 / 126 |
| Wins / draws / losses | 447 / 380 / 105 |
| First 100 in weighted order: wins / draws / losses | 49 / 34 / 17 |
| Eligible Tal anchors after exact FEN quarantine | 33,200 |
| Blocked Tal anchors | 2,645 |
| Late Tal anchors, ply ≥30 | 21,865 (none exactly quarantined) |
| v2 supervised train / v2 development-exposed | 781 / 94 |
| v2 published test-exposed / known v2 unscored test | 22 / 35 |

The original v2 split fingerprint is preserved. These are provenance
flags, not a permission to report a held-out result on the 35 unscored
test games after use in this new development cycle. Maia upstream
pretraining and untracked historical reuse are unknown. Alias protections
do not assert broader event independence.

## Reproduce

```bash
PYTHONPATH="$PWD:$DEPENDENCIES" python -m research.v6_tactical_dataset.expansion.test_corpus
PYTHONPATH="$PWD:$DEPENDENCIES" python -m research.v6_tactical_dataset.expansion.corpus \
  --archive "$ASSETS/Tal.zip" \
  --phase5 "$PHASE5_SCORE_CORPUS" \
  --evidence research/v6_independent/evidence \
  --frozen research/v6_tactical_dataset/corpus-manifest.json \
  --out "$PRIVATE_OUTPUT"
```

See `corpus-manifest.json` for aggregate counts and hashes. The output
contains only a development role, never any proposed qualification rerun.
