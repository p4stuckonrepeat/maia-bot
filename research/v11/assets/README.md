# Pinned historical game snapshot

`Tal.zip` is the unmodified completed-game PGN archive downloaded from
https://www.pgnmentor.com/players/Tal.zip on 2026-12-09.

The exact SHA256 is recorded in `../experiment-v1/manifest.json` and checked
before use. The snapshot contains the factual game scores used by the frozen
protocol; it does not add engine evaluations or fabricated clock annotations.

The GitHub runner's direct source request returned HTTP 465. Keeping the exact
snapshot here makes the experiment reproducible without changing its dataset
or repeatedly requesting a blocked source. Source attribution is preserved.
