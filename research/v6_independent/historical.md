# Independent historical benchmark of the v6 review policy

This is an offline completed-game replay of the actual v6 API's Maia3-79M Tal fine-tune and deterministic completed-review top-eight style scoring. It is not ChessDS 150M and does not estimate the live practice route's stochastic behavior, a service URL, or Elo. The same past move stack and the same legal board are passed to all arms. The historical actor, actual move and future line do not enter the model. The raw arm chooses maximum native Maia probability; the no-book v6 arm applies the pinned default style score to its native shortlist; the completed-review reconstruction uses the exact pinned opening-book FEN key and most frequent positive legal score, with the original deterministic tie rule. Full-legal native Maia NLL is available, not a purported likelihood for a deterministic top-one styled pick.

## Seven-game authenticated test intersection

The root split guard reconstructed original published v2 train/development/test memberships (1,928/263/239, with its published fingerprint), excluded 59 originally published test games, and found seven eligible games within an earlier Phase5 non-reserve screen. Exact book FEN hits are shown separately because the repertoire contains PGN-derived moves. Upstream Maia pretraining overlap remains unknown. No Phase5 reserve is read.

Each game contributes a deterministic contiguous segment of up to five mover decisions per available phase. Three- and five-turn exact windows require true consecutive own turns, same phase, and every position inside the slice. Intervals bootstrap whole games, not individual decisions; seven games are not a decisive promotion test.

| Slice | Decisions | Raw Maia exact | Styled v6, no book | Completed review with book |
| --- | ---: | ---: | ---: | ---: |
| All | 89 | 50 | 50 | 63 |
| Book FEN known | 35 | 19 | 19 | 32 |
| No matching book FEN (all late) | 54 | 31 | 31 | 31 |
| Late, no matching book FEN or v2 train 12-ply prefix | 39 | 23 | 22 | 22 |

The **13 additional exact hits** with book match all came from book-known opening positions. Style-minus-raw paired interval on all decisions is **−2.91 to +3.57 pp**; in the out-of-book slice it is **−5.00 to +6.67 pp**. That is not evidence that these reranking heuristics improve resemblance. Styled outsides were **2/32** exact triples and **0/10** fives; raw probability NLL there was .96696 with descriptive interval [.67768, 1.23088].

Out-of-book raw historical versus styled counts: pressure 7 vs 8; quiet pressure 2 vs 1; initiative 4 vs 6; exposure 13 vs 15; defense relief 2 vs 2 (all /54). These are immediate geometry proxies; exposure is not automatically a mistake. There were three actual retrospective quiet preparations (two exact styled matches) and zero sustained deficit or compensated-pressure labels; no conclusion on compensation. The source's rare motifs and the exact joint context requirements left zero common strata with the four-player comparator screen, so no comparable-player model claim is made.

## Reproduce

Use the verified repository dependencies, `split_guard.py`-generated role-specific score PGNs and checksum sidecars, and pinned release checkpoint. Work offline. The output folder also retains raw local rows for auditing; share the aggregate JSON instead of the row file if not needed.

```bash
PYTHONPATH="$PWD:$DEPENDENCIES" python -m research.v6_independent.historical_test
PYTHONPATH="$PWD:$DEPENDENCIES" python -m research.v6_independent.historical \
  --role historical-test --pgn "$FIXTURES/historical-test.pgn" \
  --book book-tal.json --checkpoint "$VERIFIED_TAL_CHECKPOINT" --n-games 7 \
  --controls "$PRIOR_SCORE_ONLY_SCREEN" --threads 2 --out "$OUT"
```

## Separate external diagnostic

The Classic Chess cohort was chosen by a fixed hash after excluding exact
games, probable aliases and shared 24-ply opening prefixes against the
entire pinned PGN Mentor archive. It is not necessarily clean against our
runtime book's transposed FEN keys, which are measured separately. All 16
games are **Tal wins from 1949–1959** (nine as White, seven as Black); the
archive is not representative and cannot be pooled with the seven-game
test. Training absence outside the pinned fine-tuning archive cannot be
certified, and 12-ply shared training prefixes are unknown here.

Repeat the command above with `--role historical-external`,
`--pgn "$FIXTURES/historical-external.pgn"`, `--n-games 16`, and a fresh
output directory alongside the matching checksum sidecar.

Of 210 screened decisions, raw Maia matched **132**, styled v6 without
book **123**, and reconstructed book-enabled review **128**. The styled
minus raw exact difference was **−4.29 pp** (paired game-cluster 95%
**−7.91 to −0.52**). Out of book it was **121/189 vs 112/189**, or
**−4.76 pp** (−8.54 to −0.58), and late out of book **82/130 vs 73/130**,
or **−6.92 pp** (−12.70 to −0.88). Opening exact agreement tied at
50/80, while middlegames accounted for eight of nine lost picks.
Late triples/fives fell **22→12 /75** and **6→2 /24**. Raw full-legal
NLL was 1.16137. The style layer increased the same-board out-of-book
pressure proxy from Tal's 20 actual decisions to 27 and quiet pressure
from 6 to 11, while exposure was 26 vs Tal's 32 and defense relief 8 vs
8. These are geometry differences, not improvements in tactics.
There were five detected actual quiet preparations (raw 4, styled 3
exact), two deficits (both got one), and no pressure-under-deficit
examples; no claims about verified compensation. The exact recorded
phase/period control matcher again had no support because this archive
is early career and all wins.

Both score panels support retaining a clean no-book baseline for future
testing. The external result is evidence against the default
style bonus in this cohort, not broad authorization to change,
promote, or deploy a different v6 policy.
