# Tal v6 expansion: what the archive supports

We expanded from a 56-case development pilot to a targeted search of
**932 completed Tal games**, with 447 wins, 380 draws and 105 losses,
1952–92. The original qualification data was not scored, annotated,
or published, and the 230-game reserve was not opened. The original
Tal Maia3-79M checkpoint and live service were not changed.

## Verified counts, by strength of evidence

“Recorded” means the exact legal played history met a reproducible
multi-ply definition. “Viable” means the unchanged independent
referee supported the actual move within the evaluated move pool at
both budgets. They are different levels of evidence.

| Category | Audit: recorded examples / strict referee result | Published development evidence |
| --- | ---: | --- |
| Sustained compensation | **115** viable through ply 6; 29 from Tal losses | **111** viable through ply 6; 28 from losses |
| Quiet attacking preparation | **225** recorded, **122** viable; 108 still show raised pressure at ply 16 | **205** recorded, **112** viable |
| Defensive resources | **225** recorded, **152** viable; 70 beat a refuted legal non-relieving alternative | **201** recorded, **132** viable |
| Zwischenzugs | **115** recorded, **80** viable; 38 beat a refuted legal immediate recapture | **111** recorded, **78** viable |
| Unsound sacrifices actually played by Tal | **4** strict refutations; one came from a loss | **4** |
| Plausible but unsound alternatives Tal declined | **86 offers** on 84 boards | **85 offers** on 83 boards; 6 boards from Tal losses |

The three replayed motif strata contain **559 distinct game/ply
fixtures** before release, not 565: six support another category.
One uncertain defensive fixture repeated an exact board. The
publisher deduplicates it and omits 46 other audited motif positions
from the original v2 test split, leaving **512 distinct published motif
boards**. Original v2 test games (even historically unscored) are
not distributed for future development. Selection uses one position
per game within each category. They include 30 quiet, 47 defensive, and 12
zwischenzug cases from Tal losses. Of those, 11/34/9 passed the stronger
viability check. The archived and referee tallies use different
measurements and are not population skill estimates.

### How the examples were found

The [pinned PGN Mentor collection](https://www.pgnmentor.com/files.html)
was scanned for actual tactical trajectories, not uniform positions
or highlight games. After source, opening-book, duplicate/availability,
and choice-count gates, the geometry pass inspected 21,495 candidate
decisions. It found **433** strict quiet preparations across 275 games
(222 still showing pressure at ply 16), **468** sustained defensive
follow-throughs across 308, and **121** intermediate-forcing-move
plus delayed-recapture sequences across 115. A capped sample preserved
100 distinct games per motif before independent scoring. A nested
supplement then attempted up to 225 games per category with the same
predicates. It added 260 new positions without recomputing the original
299; only 115 independent source games contained the exact zwischenzug
pattern. Short continuations were censored, not treated as tactical
failures.

A separate actual-risk pass found **418** post-opening, book-free
positions from 349 games where the observed material deficit was
at least two points at both plies 2 and 4. Same-board adjudication
confirmed 112 strict H6 positives, 45 viable H4-only, 4 strict
refutations, 16 no confirmed material risk, and 241 uncertain.
A second search for cases where a legal opponent capture could
punish Tal's *played* move, even if the historical opponent did
not do so, yielded 69 more tested boards and three more H6
positives but **no additional refuted Tal sacrifice**. Hindsight
risk and good compensation are not labels about Tal's intentions,
and retaining viability in a bad position does not make it winning.

### Hard negatives that were actually plausible

A hard negative is not any ugly legal move. Tal's frozen Maia
checkpoint must give the move at least **1% raw mass** and admit
it to its **top eight**. Then, blinded to the policy, Stockfish
must independently find the historical choice viable and refute
the plausible offer, with persistent material risk. Initial exact
scouting checked 480 positions (105 from Tal losses): 26 boards
supplied 27 plausible offers, 11 were strictly refuted, and **7**
also had a viable recorded historical alternative. This development
cohort conditions on the same reference that defines plausibility,
so it is not an independent test of that model.

Two additional disjoint blocks checked 3,800 and 3,600 boards.
Batch scoring only screened with a wider top-12/0.8% gate; every
prospective move was recomputed against the unchanged single-board
model and exact top-eight/1% rule before independent adjudication.
The 8th-rank and probability thresholds did not change. Spaced
screen audits did not establish exhaustive recall, and first-stage
compute limits remain.

Across all three blocks, **7,880 of 11,900 geometrically eligible
boards** were scouted, producing 371 exact-qualified offers.
Stockfish refuted 130 as strict material risks; **86** also had a
viable historical choice (84 boards, 74 games; six loss offers).
The protected-original-v2 release guard withheld one, leaving
**85 offers on 83 distinct boards**. It did not synthesize labels or
count the two offers on the same board as independent examples.
The fourth- and sixth-ply checks remain separate. The 100 target
was not reached for this category; the unscouted geometric pool
does not by itself establish more true hard negatives.

### Integrity and interpretation

The corpus starts from the existing nonreserve Phase 5 training
archive. To protect earlier evaluation, exact source games,
normalized site/year groups, ≥24-plies opening prefix and exact
protected board matches are quarantined. In particular 2,645 exact
position anchors were blocked before feature construction. The
frozen qualification game set was **reconstructed only to identify
exclusions**; no old private rows or referee judgements were
loaded. Public artifacts expose no qualification board keys or
record-level labels. New data is declared development even when
it happens to come from an old v2 test partition. Most expansion
games are documented **v2 supervised training exposure**, and
this corpus must not be used for out-of-sample performance claims.
The publisher separately withholds all earlier v2 test rows, even
when locally checked as archive diagnostics, so they cannot be
silently incorporated into a future development download.
The three disjoint systems are recorded move, neural scout and
independent referee; neither Tal nor the scout receives engine
adjudication.

The [12K/60K sensitivity referee](../ADJUDICATOR.md) uses the same
two-/four-/six-ply material and regret rules as before: ≥200 material
centipawns lost, regret upper ≤60 for viable or regret lower ≥150 for
refuted at both budgets, with defensive convergence. No unknown bounds
were promoted to verified. In the motif tests, side controls
are meaningful selected alternatives, not an exhaustive proof of
uniqueness. There are no expert reviews. Evidence supports publishing
more compensation and archived tactical sequences; it does not support
claiming 100 examples of Tal's actual unsound sacrifices, author intent
or unrestricted engine-proof accuracy.

An end-to-end smoke on eight new fixtures ran the unchanged reference,
adjudication and grouped metrics. All datasets and results are
kept separate from the independent evaluation's registered qualification,
and the public shards retain its causal fixture interface.

[Source manifest](corpus-manifest.json) · [Expanded referee totals](evidence/motif-followup-referee.json)
· [Sacrifice adjudication](evidence/sacrifices.json) · [Additional actual risks](evidence/unsound-actual.json)
· [Independent framework smoke](evidence/framework-smoke.json)
