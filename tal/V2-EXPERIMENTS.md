# Tal v2 experiments

This is an offline experiment, not a production model replacement. Run the workflow Tal v2: offline imitation experiments. It also runs on a main-branch push changing its workflow file. Three bounded CPU training jobs compare different block counts, learning rates and value-loss settings; these are combined candidate configurations, not an isolated ablation. No paid GPU, online bot session, or release upload is started by this workflow.

The protocol hashes exact game sequences and Tal's side, deduplicates, and uses fixed approximately 80/10/10 train/validation/test partitions. Only validation is used for checkpoint and candidate selection. The chosen candidate is evaluated once against fresh base Maia. Existing release checkpoints are not used because their data provenance may overlap this test set. Repeated evaluation on this test set would make it a development set; reserve new independently sourced games for future final tests. Near-duplicate or truncated game records are not eliminated by exact deduplication.

Metrics: top-one and top-three historical moves, phase and era breakdowns, train-only opening book coverage, and teacher-forced three-consecutive Tal decisions. The last metric is not a measure of autonomous combination discovery. No separate era checkpoints or related-player pretraining are included yet. Those are follow-up experiments after a baseline.

The CPU budget is a pilot; results may not beat the current deployed Tal model. Production checkpoint stays untouched. Training on the same historical archive cannot establish that the current production model has never seen these games.
