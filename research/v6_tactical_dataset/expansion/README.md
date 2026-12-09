# Tal v6 tactical development expansion

**Development data only.** This is an additive expansion of the
[registered pilot](../README.md), not a new qualification run. It
provides completed-game evidence for Tal's delayed attacks, defensive
play, intermediate moves, and sustained material trade-offs. Original
weights, independently registered evaluation, all protected data and
deployments are unchanged.

- [Expansion results](report.md) · [Reproduction commands](reproduce.md)
- [Protocol and unchanged thresholds](PROTOCOL.md) · [Corpus integrity](CORPUS.md)
- [Development fixture shards](data/) · [Machine audit and metrics](evidence/)

The fixture shards are compressed JSONL. They retain the parent
evaluation schema, exact causal histories and original mainline move,
plus separately identified factual motif evidence, known v2 exposure,
match outcomes, and bounded independent referee results. Counts fall
short of an expert-annotated reference; there are no human ratings.
Treat this as a source of examples and error-analysis material, not
a human Elo estimate, licensing of annotation prose, or proof of Tal's
intent. Do not select or promote a model using these rows.

```bash
gzip -dc research/v6_tactical_dataset/expansion/data/compensation-h6-??.jsonl.gz > compensation.jsonl
```
