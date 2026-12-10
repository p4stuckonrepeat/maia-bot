# Mode conditioning on held-out historical decisions

This is a **native context ablation**, not mode-specific neural training. The
same frozen DSC-150M weights, ratings and causal histories are used for both
contexts; only the model's time-control input changes. Event labels identify
historical Blitz/Rapid categories, not exact clock controls.

All adaptation training games and previously frozen v10/v11/neural qualification
games are excluded. The remaining sample contains eight Blitz games and one
Rapid game, with six consecutive Tal decisions per game. Selection was frozen
before inference; no candidate was tuned on these outcomes. See manifest.json,
ordered decisions-*.jsonl shards, INDEX.json, report.json and overlap-audit.json
for reproducible evidence. The exact-position audit found zero overlaps with
the 12,000 fitted adaptation positions; fixture selection was not changed.
Earlier research and upstream foundation-pretraining overlap remain unknown.

| Blitz measurement | Classical context | Blitz context |
|---|---:|---:|
| Exact Tal decisions | 28/48 | 31/48 |
| Move NLL, lower is better | 0.96372 | 0.84271 |
| Exact 3-own-decision windows | 5/32 | 6/32 |
| Exact 5-own-decision windows | 1/16 | 2/16 |

Blitz paired NLL change is -0.12101 nats, with a game-bootstrap 95% interval
[-0.20183, -0.04270]. Exact-match change is +6.25 percentage points, interval
[+2.08, +12.50]. These are encouraging **pilot** results from only eight games;
overlapping sequence windows do not increase the independent game count. The
experiment does not establish Tal's strategic reasoning, Elo or release quality.

Rapid matched 5/6 decisions under both contexts; NLL was 0.53892 versus 0.47319.
One game cannot estimate population uncertainty, so its bootstrap intervals are
explicitly suppressed. No Bullet historical reference is inferred.

## Games with enforced clocks

`clock_arena.py` compares current v11 search against itself, classical versus
selected-mode context, with the same clock-allocation rule and observed
historical opening book. The parent enforces wallclock deadlines and terminates
the inference worker on flag fall. A test exercises an unresponsive worker;
increment cannot rescue an expired clock. Startup/warmup are excluded from move
clocks; actual move time includes inference, history replay and local IPC.

The first Bullet pair used **60+0**, from the standard starting position, with
reversed colors. Both games completed without an adjudicated cap:

- Mode context as White: won by checkmate at 121 plies.
- Mode context as Black: draw by automatic fivefold repetition at 109 plies.

Clock deductions, legal histories and final results were replay-verified.
This two-game score is not a calibrated strength estimate. No learned adapter
participated. Bullet PGNs and per-move clock records are in ../clock-ablation-v1/.

A single Blitz pair at **180+2** was launched with a 450-second per-game safety
cap. The first game completed: mode context as White lost by checkmate at 150
plies; moves and clocks were replay-verified. The reverse-color game also
completed: mode context as Black lost by checkmate at 119 plies.
That loss prevents treating the positive historical pilot as proof of stronger
complete-game play. Safety caps and
technical failures remain unfinished, never converted into wins or draws.
No additional training or parameter sweep was launched.

The timeout draw rule uses conservative python-chess insufficient-material
detection; it does not prove all theoretically dead positions. Neither local
clock measurements nor these games establish online latency or undetectability.

Reproduce the historical measurement with:

```bash
python -m research.v11.mode_holdout --checkpoint /path/dsc-150m-v1.safetensors
```

Do not overwrite existing clock games. Reproductions should use a new output
directory and preserve the original evidence.
