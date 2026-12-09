# Tal v6 tactical reasoning dataset

**Offline research, not a model update.** A verified game-score corpus,
public development cases with structured machine annotations, and the
first baseline from the actual Tal-tuned Maia3-79M checkpoint. The two
historical roles contained 24 completed games each; 56 cases per role
survived fixed case selection. The new qualification's rows are not
published. The older 230-game reserve was not opened.

[Development expansion: targeted mining, larger datasets and results](expansion/README.md).

- [Findings and limitations](report.md) · [Reproduce the benchmark](reproduce.md)
- [Data provenance and split](CORPUS.md) · [Corpus fingerprints](corpus-manifest.json)
- [Development files](development/) · [Aggregate results](evidence/)
- [Adjudication rules](ADJUDICATOR.md) · [Blind expert review protocol](annotation.md)

The public development JSONL contains causal histories, the played move,
independently mined legal alternatives, retrospectively observed
geometric tags and censored continuation outcomes. Separate aligned
files contain independently adjudicated engine evidence, the unbooked
checkpoint's predictions, and a distinct development-only hard-negative
diagnostic. Neither machine tags nor finite-engine evaluations are
human chess annotations; expert votes are **not collected**.

No Stockfish move is used by the Tal reference, scorer, selector for the
registered panel, study interface, or existing service. Stockfish is
an isolated offline adjudicator only. The original weights and all
existing branches and deployments were left untouched.
