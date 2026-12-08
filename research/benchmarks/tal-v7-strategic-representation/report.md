# Tal v7: stratify strategic signal before using it

**No policy adaptation or promotion.** The player-conditioned models did
not make better strategic forecasts. Frozen ChessDS 150M and default
decoding remain the reference, v6 is unchanged, and the 230-game reserve
was not read. There is a modest archival player-recognition signal, but
it did not establish actionable player-specific forecasting.

## Data and coverage

Tal, Bronstein, Petrosian and Karpov; 1961–81, factual completed game
scores. **280 train / 64 development / 68 screen games**, exactly
balanced across actors by five-year era and color in each split, from
**29 / 8 / 9 distinct normalized event-site-year groups**. This is a
new nested split inside the earlier training-event allowlist, not a
claim that it was untouched by every older study. Exact/truncated scores
and focal-player head-to-heads were rejected. The separate earlier
Tal-only screen was used only as a frozen check.

Elo coverage itself is informative: both ratings appear for **7/17 Tal,
11/17 Bronstein, 14/17 Petrosian, and 16/17 Karpov** screen games.
Adding Spassky or Korchnoi would have reduced matched train/dev/screen
support to **39/15/14** or **34/11/15** per actor, respectively, below
the predeclared 60/15/15 floors. Both were audited with legal scores
but not silently added. No annotation material was ingested.

## Self-supervised targets and player-conditioned forecasting

The state extractor retained **2,526 / 502 / 525** causal anchor
positions in train/dev/screen. One/two/four-turn observed training cells
include **2,434 / 2,390 / 2,210** for ordinary pressure, pawn and king
cover changes, and **1,002 / 976 / 880** for retaining an existing
attacking piece. Pressure while still down material had only
**287 / 92 / 44** valid cells. This is richer supervision than a composite
attack label, but the longest compensation proxy is still sparse
and does not establish a sound sacrifice.

Errors below are masked mean absolute errors on train-standardized dense
targets; lower is better. The cheap current-context model includes
material, pressure and mobility, not just metadata.

| Architecture or control | Held-out MAE |
| --- | ---: |
| Current context only | 0.32774 |
| Global snapshot + player ID | 0.33907 |
| Global ordered history + player ID | 0.34130 |
| Global ordered history, no player ID | 0.33783 |
| Global ordered history, shuffled player training labels | 0.33826 |
| Lineage-rich snapshot + player ID | 0.36233 |
| Lineage-rich ordered history + player ID | 0.36567 |

For the **17 Tal screen games**, correct ID in the ordered global
model was worse than shuffled ID by **0.01213 MAE** (paired whole-game
95% **+0.00660 to +0.01783**), and worse than incorrect known IDs averaged
together. Dropping era/rating fields reduced but did not remove the
shuffled-control deficit: **+0.00529** (+0.00137 to +0.00922).
The richer lineage arm also failed to beat simpler context at this
capacity; that doesn't show lineage is intrinsically useless.

On a separate **20-game Tal-only screen** (149 eligible middlegame
anchors, prior historical screen but not used in this fit), the frozen
global head returned correct-ID MAE **0.31411** versus **0.29977**
without ID: **+0.01434** (95% **+0.00912 to +0.02042**). With era/rating
withheld the contrast was still **+0.00680** (+0.00321 to +0.01040).
No weights were updated in that external check.

## Identifying an archive player is not forecasting that player's decisions

Fit-only standardized ridge probes on game-aggregated identity decisions:
current-position plus metadata scored **27/68** exact; adding residualized
learned global history scored **29/68** and lowered game NLL
**1.33923→1.29239** (paired event 95% delta **−0.07406 to −0.00524**).
Both identified Tal on **6/17** games. A shuffled-label control scored
20/68 overall; adding handcrafted temporal/lineage summaries scored
31/68, with an accuracy contrast interval spanning zero
(−5.36 to +14.58 pp). The identity result is not proof of style separation.

When the encoder was learned without era/Elo inputs, the incremental
global identity NLL interval crossed zero (**−0.08102 to +0.03664**).
Strict predeclared common rated cells (same 5-year era, 150-point bins
for both ratings and color with fit support for every actor) retained
only **23** screen games in **four** events. Position controls and learned
history both identified 9/23; handcrafted lineage identified 12/23,
with very wide event-cluster uncertainty. Opening and current board
features are controlled, but opponent selection, archival practices,
Elo missingness and distribution changes remain plausible explanations.

## Beyond frozen ChessDS 150M?

Same cached native features and fixed rows for all probe arms:
**500 fit / 191 development / 204 screen** positions, 68 screen
games, 9 events, 5,273 supported matched target cells. Comparing
forecast NMSE (variance-normalized per target):

- Add pooled frozen ChessDS to current-board controls: **+0.00557**,
  paired game 95% **−0.00847 to +0.01884**.
- Add ordered learned global history beyond position + ChessDS:
  **−0.00974** (game CI **−0.02247 to +0.00388**, event sensitivity
  **−0.02255 to −0.00312**). The scrambled-history version gave
  **−0.00930** on identical data. Lineage latent: **+0.00697**
  (game CI **−0.00748 to +0.02302**).
- Add learned global history to the richer position + ChessDS + dense
  hand-history comparator: **−0.00613** (game CI **−0.01035 to −0.00228**).
  Snapshot and scrambled alternatives gave **−0.00604** and **−0.00624**.
  The combined model still trailed the simpler position-only baseline
  by **+0.00961** in point estimate. No reliable Tal-only increment.

These are pooled linear probes, not a claim that the full 150M network
contains no relevant information. The positive conditional increment
does not identify learned temporal order as its cause.

## Label sensitivity and censoring

Thirteen prespecified geometric variations, computed on earlier
non-reserve train/dev/screen only. On the exact same **1,158** held-out
Tal decisions with four possible replies, **43** launches met the
baseline onset definition. Coherent continuations at **two / three /
four replies** were **10 / 6 / 4**, with quiet lead-in only **2 / 1 / 1**.
Relax onset +0.10→+0.05: **43→99** launches but still **six coherent,
one quiet**. Relax the retention criterion: **6→13** coherent
(+16.28 pp of launches; game-cluster 95% **+5.56 to +28.26**) but still
**one quiet lead-in**. Testing only the endpoint also labeled 13; it
conflates continued pressure with release and rebuilding. Due to metric
quantization, +0.075 and +0.10 give identical retention counts. Ignoring
absolute pins or relaxing exact piece IDs barely changed this screen.

Of 52 screen onsets, seven ended too early for three replies, two of
which had already failed the test. The five unknowns produce worst/best
bounds **6/52–11/52 (11.54%–21.15%)** for baseline persistence. Early wins
or mate are not unconditionally coded as successes, and an unavailable
reply is not unconditionally coded as a failure. After positional
matching, Tal's persistence difference vs his actual opponents was
unresolved (baseline **+4.65 pp**, 95% **−24.57 to +29.43**).

**Research decision:** preserve the dense extractor and nuisance-control
benchmarks; reject using the current player-conditioned or hierarchy
heads to adapt the opposed move policy. A useful next test needs better
cross-event and Elo overlap and a latent objective that beats both the
snapshot and permuted-history controls. All runs were bounded CPU
pilots. No annotation text, policy training, deployment, or reserve
evaluation was performed.

- [Machine-readable results and provenance](measurements.json)
- [Method and reproduction](../../V7_STRATEGIC_REPRESENTATION.md)
- [Automated checks](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48117876261)
