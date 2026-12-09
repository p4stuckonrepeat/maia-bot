# Findings: material risk is not the same as calculated compensation

This is a calibrated **pilot benchmark and public development dataset**,
not a definitive tactical rating or release gate. It keeps three sources
distinct: a played move from an archival score, retrospective chess
geometry on the recorded continuation, and a bounded engine evaluation
of explicitly hypothetical alternative moves. No historical game
annotation was used as training or fixture supervision.

## Verified games and scope

The [PGN Mentor Tal archive](https://www.pgnmentor.com/files.html) was
hash-verified and reconciled with the exact archived fine-tuning
protocol for the [Tal Maia3-79M release](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/tal-v2-model).
Cases were eligible only from the original **v2 test** role, intersected
with a known Phase 5 nonreserve partition. The original v2 train and
selection games, 59 publicly scored v2 test games, and known fixtures and
aliases from the [independent v6 baseline](https://github.com/p4stuckonrepeat/maia-bot/blob/e7f5d2c84ff49110676238a7ac44e70b0b9d90b2/research/v6_independent/report.md)
were excluded. Neither role uses the 230-game reserve. Original v2
validation, published test, and training boards were not used for
reference evaluation.

Each role had **12 Tal wins, seven draws, and five losses**, with ten
White and fourteen Black games matched by result, color and decade.
The development and qualification roles have no shared normalized
site/year, 24-ply opening prefix, exact game ID, or selected causal
position key. An additional [exact-position audit](evidence/exact-overlap-audit.json)
scanned 46,003 original train, 5,888 original validation and 1,332
published-test post-opening Tal turns and found zero exact matches to
any of the 112 fixtures. The opening book was excluded before selection
(72 book positions skipped per raw cohort). Short openings can still
overlap and unknown upstream pretraining or earlier v7 research exposure
cannot be ruled out. Only aggregates and fingerprints for qualification
are here. Its deterministic reconstruction is reproducible, so it is
not a permanently secret final test for future tuning.

## What the cases test

The registered panel selected at most 56 positions per role, at most
three per game, from legal completed historical scores. Positions
started at ply 24 or later, with at least three legal alternatives and
no in-book choice. The case miner never asked the model or the engine
what to select. It contrasts played choices with legal apparent
attacking opportunities and quiet options, not just famous finishes.
An ordinary quiet control is not advertised as a matched experimental
control. Categories are overlapping descriptive proxies; counts below
are **one primary stratum per case**, not prevalence estimates:

| Primary stratum | Development | Qualification |
| --- | ---: | ---: |
| Observed material offer | 8 | 8 |
| Quiet attacking preparation | 8 | 8 |
| Defensive resource or check | 8 | 7 |
| Intermediate check/capture and delayed recapture | 2 | 4 |
| Multi-move forcing combination | 8 | 8 |
| Opponent forcing counterattack pattern | 6 | 7 |
| Declined tempting material risk | 8 | 7 |
| Quiet control | 8 | 7 |
| **Cases / contributing games** | **56 / 22** | **56 / 21** |

A historical *offer* means the actual material balance fell while a
moved-piece or pressure proxy indicated risk. Quiet preparation has
delayed pressure, not an immediate noisy move; counterplay and
defense use geometry and observed forcing replies, not inferred plan
or necessity. Zwischenzug requires an actual intervening forcing move
before an observed recapture; six such primary cases are too few
for a stable isolated capability estimate. Continuation snapshots go
through 16 plies, and missing horizons are right-censored, not failures.

## Bounded adjudication and negative examples

The [pinned Stockfish 17.1 build](https://github.com/official-stockfish/Stockfish/releases/tag/sf_17.1)
independently evaluated prespecified root moves and unrestricted
comparators at 3K/15K nodes, depth at most 10/14, one thread and a
reset search table. The same candidate pool is then re-searched at
both budgets. Compared with the best evaluated root, a move is
**viable** only if both regret upper bounds are ≤60 engine centipawns;
it is **refuted** only if both lower bounds are ≥150. A material-risk
designation additionally requires ≥200 material-centipawn loss at
both 2 and 4 plies, in both PVs, and convergent defense. Six-ply
compensation is separately checked. Reported engine bounds are not
statistical intervals and the evaluated move pool is not an exhaustive
proof. A sound choice within a losing position does not make the
position winning.

| Machine result | Development | Qualification |
| --- | ---: | ---: |
| Designated alternatives including Tal's move | 147 | 150 |
| Viable material risk through 4 and 6 plies | 1 | 1 |
| Refuted material risk | 24 | 27 |
| No sustained material risk | 22 | 27 |
| Uncertain material-risk classification | 100 | 95 |
| Refuted tempting offers | 18/35 | 19/38 |
| Viable historical move vs strictly refuted sacrifice | 8 | 6 |

The main limitations were one-sided regret bounds (84/87) and too-short
four-ply lines (77/66) in development/qualification. The machine is
much better supported as a source of **negative** examples than of
reliable compensation positives. At sixteen recorded plies, only
38/34 cases were still observable; enduring pressure while down
material never met the strict conjunction. A geometrically plausible
offer, realized material deficit, and genuinely compensated sacrifice
are intentionally not treated as synonyms.

### Difficulty and sensitivity: development only

The independent candidate miner made many attacks that were plausible
geometrically but **not** to the reference: only 2/35 in development
and 6/38 in qualification made its top eight, and only one of all 73
had at least 1% raw mass. Accordingly, the model's strong
historical-over-dangerous-alternative preference in these cases is
not evidence of nuanced restraint. The registered panel did not
condition on model scores.

A separate **development-only** scout selected the highest-weight
at-risk alternative with ≥1% raw probability in the existing top
eight when the actual move was not itself a cheap or observed offer.
This produced **eight** credible alternatives across six games. The
benchmarked raw policy put **1.32–12.39%** on them. At fixed 12K/60K
nodes, **five** were refuted, **four** while Tal's historical move
remained viable, and **one** of those four also satisfied the strict
persistent-material criterion. The focus is hard negatives rather than
simply adding implausible attacks. These model-conditioned discovery
cases are public development examples only and are not an independent
test of the model that selected them.

Re-adjudicating the original 56 development boards at 12K/60K, without
changing thresholds, moved uncertain classifications from **100 to
57**, and viable material risks from **one to three**. All earlier
resolved material-risk labels kept their original classes in this
particular sensitivity. The qualification judgments were not retuned
or rerun at the deeper budget. See [transitions and hardened cases](development/release-manifest.json).

Two publicly inspectable examples:
- **50.Rxf4**, Tal–Spassky, Tbilisi Candidates final 1965, round 9:
  the referee returned zero relative regret and a two-point lower
  material balance through six plies at both main budgets. Tal later
  lost; the label is not “winning sacrifice” and the board was already
  under attack. [Independent archival score cross-check](https://share.chessbase.com/SharedGames/share/?p=xQOSjszOckSXRkqA8UuJ7JZDJSRtRdFukZFsjd5XUCX7x65GPlvBJXYRlCXvqWPy)
- **18…Qg6+** rather than **18…Nxf4**, Semkov–Tal, Albena 1984:
  in the development hard set, the hypothetical knight capture had
  1.81% raw probability but at least 157 cp relative regret at both
  sensitivity budgets. The historical move had zero relative regret
  within the evaluated roots. This does **not** vindicate Tal's earlier
  sacrifice or say the position was sound. [Semkov’s published account, used only to corroborate the recorded move](https://www.newinchess.com/media/wysiwyg/product_pdf/8981.pdf#page=5)

## Actual Maia3-79M benchmark

The [official pinned Maia3 implementation](https://github.com/CSSLab/maia3/tree/1e13597c42d4858b7cfd7cfdae01e297263364b2)
strictly loaded the identical Tal-tuned 79M checkpoint as the independent
v6 evaluation, no ChessDS substitution. Raw likelihood uses all legal
moves. The v6 styled recommendation is deterministic argmax of its
original unbooked eight-candidate weights, not a sampled replicate.
Neither path saw adjudication, tags, alternatives or actual continuation
during model inference.

| Fixed case role | Raw exact | Styled exact | Styled − raw, paired 95% | Raw NLL | Actual excluded by style shortlist |
| --- | ---: | ---: | ---: | ---: | ---: |
| Development | 40/56 | 38/56 | −10.91 to +3.39 pp | 1.004 | 2/56 |
| Qualification | 36/56 | 36/56 | −5.17 to +5.17 pp | 0.949 | 1/56 |

Uncertainty resamples whole historical games, not individual decisions.
There is no reliable improvement from styling here. Finite, tempting
alternatives often weren't seriously ranked by either policy. The
qualified safe-versus-strictly-refuted subsets (8 and 6 cases)
are too small for a strong capability claim, even with both policies
preferring Tal's move in every such pair.

## Annotation reliability and what remains

Two independent blinded reviewers can be given historical and
hypothetical tasks separately. Engine verdicts, model probabilities,
candidate ordering and actual move identity in the hypothetical stage
are withheld. The workflow distinguishes unknown and not applicable;
agreement is measured on aligned reviewer items by chess game. The
format was smoke-tested using eight actual public development cases
with no human votes. **No expert review, expert-agreement score,
or reliable positive compensation threshold was established.** Do not
train on the qualification set or treat the unreviewed development
labels as expert truth. A next independent test should use genuinely
new accessioned matches with selectively deeper defensive adjudication
and actual paired chess reviewers, especially for intermediate moves,
quiet preparation, durable compensation, and plausible counterattacks.

The run used existing local CPU only; no training or inference endpoint.
The source corpus and benchmark were sized before policy comparisons;
both deeper analysis and model-conditioned mining are explicitly
development sensitivity exercises rather than qualification results.
