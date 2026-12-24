# Timing comparison against the first practice release

The practice board was already varying openings, offering draws and resigning. The next measurable discrepancy was independent sampling of successive delays. Each board now carries its own previous timing percentile on a normal scale. The sampler combines that value with one new independent draw using the training games' estimated lag correlation. The next percentile drives the existing lookup. This preserves the random draw count and avoids any cross-game timing state. Caruana also uses partially pooled timing distributions by phase and time pressure on non-recaptures. Tal keeps the original distribution. No network, evaluation threshold or playing-strength setting changed.

## Reproduce

Follow EVALUATION.md for the archives and row generation. Run the following in order. Only add --write to the first command when rebuilding the first release timing files. Add --write to the second command to install the new fit.

    python src/compare.py tal.rows bullet.rows rapid.rows
    python src/pace_eval.py rapid.rows bullet.rows

The game hash determines train/test membership. Only training rows determine fitted coefficients. We inspected held-out results to reject phase-specific rapid and separate phase-specific recapture distributions, so treat this as an exploratory comparison. We used 50 paired samples per decision and average the per-replay statistics. The previous report pooled all draws. The rapid reference is four Caruana games, not Tal clock data. The bullet reference covers 55 games. Results exclude browser, server and network latency.

TV means total variation distance, half the sum of absolute differences in probabilities. Zero is a perfect match. Phase/time uses opening, middle and endgame crossed with duration bins at 0.3%, 1%, 2.5% and 5% of the starting clock. Sequential TV compares adjacent same-game decisions in three log-time residual bands split at -0.5 and +0.5. Lag is Pearson correlation of consecutive residuals. Instant means at most 300 ms, long means over 5% of starting time. Each block below gives human, previous and revised.

```
tal 138 decisions, fitted lag 0.032
median p95 instant_recapture% long% entropy_r residual_lag phase_time_TV sequential_TV
[ 3.95   28.46   29.4118  5.0725  0.3732  0.2103  0.      0.    ]
[4.04720e+00 3.03738e+01 3.28750e+01 5.14490e+00 3.67500e-01 1.97000e-02
 1.80000e-01 1.40000e-01]
[ 4.06   30.3568 32.75    5.1884  0.367   0.05    0.1812  0.131 ]
caruana 2563 decisions, fitted lag 0.107
median p95 instant_recapture% long% entropy_r residual_lag phase_time_TV sequential_TV
[ 0.7     2.59   41.5225  3.1994  0.1848  0.1464  0.      0.    ]
[6.44400e-01 2.57710e+00 4.65556e+01 3.35000e+00 2.29600e-01 1.40000e-03
 6.28000e-02 5.75000e-02]
[6.63000e-01 2.60440e+00 4.65294e+01 3.52790e+00 2.28700e-01 1.04800e-01
 3.87000e-02 3.74000e-02]

```

Sequential TV improved for both. Rapid phase/time TV slightly worsened. Caruana's long-think frequency increased from 3.35% to 3.53% against 3.20%. Tal's median moved away from the proxy by 13 ms. No claim of statistical significance.

## Move quality

In the previous fixed-clock replay, splitting at policy entropy 1 nat gives the following winning probability losses in percentage points. Tal low/high human 1.29/1.79 and bot 1.00/1.80. Caruana low/high human 1.62/2.86 and bot 1.13/2.35. Harder positions already drew larger mistakes. Caruana remains too accurate in both groups. We did not lower engine weights because the strength impact is unknown. The phase breakdown remains in EVALUATION.md. Tests with Stockfish 18 and seed 71 matched 40 successive moves per player between versions on identical clocks. That is a regression check only. Real time management may change results. Neither playing Elo nor network top-1 accuracy was remeasured.
