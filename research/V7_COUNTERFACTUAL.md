# Tal v7: pressure versus material exposure

This is an isolated, offline follow-up to the
[causal-history benchmark](benchmarks/tal-v7-causal-history-2026-12-08.md).
V6's research-only depth-8/rank-8 adapter appeared to create pressure more
like Tal in four starts, but the result is not strong enough to adopt it.
The adapter is the *research* starting point. All model and service files
used by the existing deployment stay unchanged.

## Counterfactuals, not an aggression score

For non-check middlegames, take the three highest v6 policy moves plus the
highest-ranked quiet and pressure-generating alternatives when distinct.
The historic move never expands that pool. Compare each candidate after up
to three Stockfish replies at 250 and 1,000 total nodes, with a cleared
search hash. Regret is measured against the best among the same searched
alternatives, not an oracle. Immediate moved-piece exposure and sustained
material deficit within a searched reply line are **risk proxies**, not
proof of a deliberate sacrifice. A risk is called regretful in reporting
when the candidate loses at least 100 cp relative to the same-position
alternative at both budgets. Compensated-risk proxy requires both losses
at most 35 cp.

A stable top defense and a gap to the second examined defense at both
budgets are **engine reply selectivity**, not human difficulty or an
"only move". Actual historical replies are used as a retrospective check,
never as candidate inputs. Quiet delayed pressure requires two or more
near-best replies, every such examined line traced four plies, and
pressure still elevated near the end. Unsupported short lines abstain.
An extra depth check uses 1,000/4,000 nodes, not to retune the model.

Fit two identical bounded legal-move rerankers over v6: maximum likelihood,
and likelihood plus a historical pairwise objective. Only give extra
weight to pairs where the observed historical choice is compatible with
two-budget evidence (for instance, a sound quiet or compensated choice
over an avoidable material exposure). There is no global pressure bonus.
An unsearched move receives exactly zero residual; it remains a legal
choice. Before scoring the held-out screen, examine any unsearched move
that might win under the stated residual bound, for evaluation only.

[Chess concept validation](https://doi.org/10.1073/pnas.2406675122) motivates
checking heuristic labels separately from interpretation. The
[Stockfish FAQ](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html)
distinguishes engine score calibration from human outcomes. There is no
licensed or attributed annotation corpus in this run.

## Reproduce

Use the CPU dependencies and verified model/config in [V7.md](V7.md), the
v6 internal artifact listed there, the pinned PGN Mentor archive, and
Stockfish 17.1. The probability collector mechanically verifies that
shared-prefix FP32 output matches both native policies.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python -m research.v7_counterfactual_data --assets assets --archive Tal.zip \
    --v6-internal policy_distill.pt --output data
for part in fit dev screen; do
  python -m research.v7_counterfactual_benchmark collect --partition "$part" \
      --data data --cache cache --output results --pairs research/benchmarks/tal-v7-counterfactual/prior-v7.json \
      --stockfish /path/to/stockfish
done
python -m research.v7_counterfactual_benchmark fit --data data --cache cache \
    --output results --pairs research/benchmarks/tal-v7-counterfactual/prior-v7.json
python -m research.v7_counterfactual_benchmark score --data data --cache cache \
    --output results --pairs research/benchmarks/tal-v7-counterfactual/prior-v7.json
python -m research.v7_counterfactual_depth --data data --cache cache \
    --pairs research/benchmarks/tal-v7-counterfactual/prior-v7.json --stockfish /path/to/stockfish --output depth.json
python -m research.v7_counterfactual_rollouts run --help
python -m research.v7_counterfactual_rollouts summarize --help
```

The fit sampler uses 64 prespecified games from the original 192 and four
decisions per game where available. The next 32 are development. The game
screen begins after the first 368 from the hashed, exact/prefix-deduplicated
archive order; the next 48 are disjoint from the named prior v7 screens.
Unknown upstream pretraining and prior untracked account experiments cannot
be excluded. Frozen fit settings, source hashes and whole-game bootstrap
intervals are part of the results. The standalone opening-cluster sample is
separate and uses only actual play, not the historical reply.

For the explicit four-ply counterfactual sensitivity check, run
`python -m research.v7_counterfactual_preparation --help`. It traces
four plies after each candidate along defenses that are plausible at
both 1,200 and 4,800 nodes, independent of stored principal-variation
length. This exploratory fit-pool check does not change model weights.

[Read the measured follow-up results](benchmarks/tal-v7-counterfactual/report.md).
