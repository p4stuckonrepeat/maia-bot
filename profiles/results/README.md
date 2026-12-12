# Local pilot

One color-reversed Ruy Lopez pair per cell. Untimed, real FP16 models and Stockfish 17.1. No platform rating anchor. Each game ends in a verified terminal or claimable result. Replay using `python -m profiles.calibrate --pilot profiles/results`.

| Target | Pipeline | W/D/L | Points | Compute above window | All rejected |
|---|---|---|---|---|---|
| Tal 2720 | multipv_reweight | 0/2/0 | 1/2 | 0/83 | n/a |
| Tal 2720 | maia_sample_vet | 1/1/0 | 1.5/2 | 0/104 | 0/104 |
| Hiraku 3200 | multipv_reweight | 0/0/2 | 0/2 | 5/70 | n/a |
| Hiraku 3200 | maia_sample_vet | 0/1/1 | 0.5/2 | 3/164 | 1/164 |

Four concurrent local matches included cold loads. No Elo comparison can be inferred from this sample. The alternate gained half a point per profile. Its single empty survivor set shows why the veto has exceptions.

## Separate loopback HTTP smoke test

CPU Uvicorn, POSTURE demo, PONDER 1, authenticated /precompute then /move from the starting FEN. Both endpoints returned 200 in all four cases. GET /health reported four moves, zero overruns and calibrated false.

| Target | Pipeline | Move | Server ms |
|---|---|---|---|
| Tal 2720 | multipv_reweight | e2e4 | 2094 |
| Tal 2720 | maia_sample_vet | g1f3 | 2724 |
| Hiraku 3200 | multipv_reweight | g1f3 | 387 |
| Hiraku 3200 | maia_sample_vet | e2e4 | 534 |
