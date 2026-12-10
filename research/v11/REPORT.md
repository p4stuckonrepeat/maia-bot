# Tal v11 measured status

**experiments pending. No live promotion.**

The first candidate changes search and model input context; its foundation weights remain frozen.
A separate neural adaptation experiment is reported independently.

| Sample | Policy | Tal matches | Move NLL | Exact 3-decision sequences | Exact 5-decision sequences |
|---|---|---:|---:|---:|---:|
| development | v10 | 39/60 | 1.10908 | 9/39 | 2/19 |
| development | v11 | 39/60 | 1.12232 | 8/39 | 2/19 |
| development | v11_classical_input | 40/60 | 1.10053 | 10/39 | 2/19 |

## Qualification gates

Qualification pending.

## Autonomous games

| Mode | Wins | Draws | Losses | Unfinished |
|---|---:|---:|---:|---:|
| bullet | 0 | 0 | 0 | 0 |
| blitz | 0 | 0 | 0 | 0 |
| rapid | 0 | 0 | 0 | 0 |
| classical | 0 | 0 | 0 | 0 |

Unfinished games remain unadjudicated. These unrated games establish no platform/FIDE Elo.

## Neural adaptation

Neural run pending. No learned improvement claimed.

## Reference and limits

The Insights reference covers 69,039 Tal moves from 1,927 completed training games. The source has no clock/time-control labels, so per-mode historical fidelity is unverified.
Game-level confidence intervals and prior research/pretraining exposure limitations remain in the JSON reports.
Evidence shard ordering and exact hashes are recorded in INDEX.json. No undetectability claim is supported.
