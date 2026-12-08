# Tal v7 offline benchmark, 2026-12-08

**No model promoted.** The targeted ranking arm merits another independent
test, but none demonstrated broad, reliable improvement in historical Tal
resemblance. The shipped research changes add causal history, control arms,
and reproducible retrospective evaluation. They do not affect the service
or change any deployed checkpoint.

## Matched completed-game screen

1,814 Tal decisions across 48 completed games (23 white, 25 black; 1954–1991).
Every policy sees the identical legal move set and historical prefix. The
first 320 games in the deterministic archive order are excluded from this
screen. The first 192 and next 32 are fitting and development sets,
respectively. Exact and truncated game copies were excluded, and normalized
game date, players, event and round had no exact match from earlier blocks.
Neither unseen foundation pretraining nor independence of shared events
can be certified. Reproduction, checkpoint identity, and limitations are in
[the experiment guide](../V7.md).

| Policy | Exact Tal moves | Historical NLL ↓ | Novel late triples / 1,003 | Novel late fives / 921 |
| --- | ---: | ---: | ---: | ---: |
| ChessDS 150M / v6 serving reference | 1,148/1,814 (63.29%) | 1.101411 | 205 | 65 |
| v6 internal depth 8, rank 8 | 1,144/1,814 (63.07%) | 1.088349 | 195 | 51 |
| v6 calibration (imitation control) | 1,148/1,814 (63.29%) | 1.102576 | 206 | 63 |
| Prior v7 position retrieval, filter corrected | 1,148/1,814 (63.29%) | 1.101411 | 205 | 65 |
| Matched-width current position only | 1,146/1,814 (63.18%) | 1.103101 | 203 | 64 |
| Causal 4+8+16-ply history | 1,147/1,814 (63.23%) | 1.102159 | 200 | 62 |
| Shuffled-history control | 1,148/1,814 (63.29%) | 1.101387 | 202 | 64 |
| Causal 4-ply history | 1,148/1,814 (63.29%) | 1.102622 | 206 | 65 |
| Causal 4+8-ply history | 1,147/1,814 (63.23%) | 1.102143 | 200 | 62 |
| Causal history + balanced targeted ranking | 1,150/1,814 (63.40%) | 1.102212 | 210 | 71 |

### What changed (paired by whole game, 3,000 bootstrap resamples)

- Targeted ranking corrected five foundation picks and lost three. Its
  overall gain was **+0.11 percentage points**, with exploratory 95% CI
  **−0.16 to +0.44 pp** versus 150M and **−0.33 to +0.98 pp** versus the v6
  internal adapter. Novel late triples improved by 0.50 pp (95% CI
  −0.23 to +1.45 pp) and fives by 0.65 pp (0.00 to +2.01 pp). Against v6
  internal, it matched 20 additional fives, a 2.17 pp gain (95% CI
  +0.86 to +3.77 pp). Its NLL was worse than v6 internal (+0.01386, 95% CI
  +0.00472 to +0.02319). These are exploratory intervals, not a promotion
  threshold passed on an independent final set.
- Plain 16-ply conditioning made Tal's moves less likely than 150M (NLL
  +0.00075, 95% CI +0.00013 to +0.00135) and less likely than the shuffled
  control (+0.00077, CI +0.00027 to +0.00129). Shorter windows, position-only
  and shuffled features did not establish a win. Development chose **zero**
  strength for the corrected prior v7 retrieval. This is negative evidence
  for coarse pressure trajectories as general-purpose memory, not proof
  that Tal's prior planning was irrelevant.
- The v6 internal adapter lowered NLL (−0.01306, 95% CI −0.02237 to −0.00424)
  while losing 14 novel late fives and eight endgame picks. It is the
  better probability model on this screen, not the better greedy imitator.
- Targeted ranking predicted 50/67 immediate pressure-growing choices
  (same as 150M), with 15/486 false positives versus 16/486. Quiet pressure
  recall was unchanged at 24/36, with 6/333 false positives versus 7/333.
  Both paired false-positive intervals include zero. Actual historical
  quiet-preparation (32/61) and sustained-deficit (4/10) exact matches were
  unchanged. Check-response and endgame exact matches stayed 78/88 and
  310/513; in-check NLL still got slightly worse. Ten deficit decisions
  cannot establish a sacrifice benefit. None of these proxies establishes
  what Tal intended.

### Compensation, initiative, and restraint

The separate development audit checked 20 retrospective quiet-pressure
buildups and three sustained material deficits against Stockfish at 2,000
and 8,000 nodes. All 23 scored no more than 75 centipawns worse at both
budgets under that audit; they are an illustrative sample of historically
played moves, not a comparison with an equal set of declined attacks or
proof of soundness. A useful next test would match plausible attacks and
quiet alternatives on the same board, including opponent replies under
equal search budgets and a separate human review of intent. That would
test the **timing** of pressure rather than assert that more aggression
is more Tal-like. The unresolved annotation locator audit was not used.

CPU-only, same verified ChessDS 150M weights and config. Seven unit tests
plus the candidate fit/serialization smoke passed locally and in
[GitHub Actions](https://github.com/p4stuckonrepeat/maia-bot/actions/runs/48103452460).
Small CPU windows and manually unverified annotations constrain conclusions;
no final architecture, deployment or training-rights claim.

## Closed-loop cross-check

20 offline starts: Sicilian and Queen's Gambit, each color, for each of five
policies. Stockfish 17.1 used 600 nodes per reply, fixed hardware and engine
binary, with a 200-ply cap. Sixteen games terminated under the rules and
four reached the cap; the latter are not draws or style samples. Each arm
other than v6 internal recorded one win, two draws, and one capped game.
V6 internal recorded one win, one draw, and two losses. Wins were **not**
a model selection metric.

Targeted ranking changed just one of its four recorded trajectories
relative to 150M and did not close the pressure-creation gap. On common
supported late strata, the standardized pressure-growth rate was 0.13%
for targeted ranking (49 matched opportunities), 1.81% for 150M (62), and
11.09% for Tal's historical games (469). The v6 internal arm was 11.77%
(60), but chose the moved-piece-exposure proxy more often than historical
Tal (2.83% vs 0.47% on supported strata). With so few games and two opening
families, these are descriptive warnings, not confident personality or
strength rankings. The targeted arm was played as a post-screen diagnostic,
not an independent confirmation of the sequence gains.

- [Machine-readable measurements and settings](tal-v7-causal-history-2026-12-08.json)
- [Standalone game scores, including labeled caps](tal-v7-offline-games-2026-12-08.pgn)
