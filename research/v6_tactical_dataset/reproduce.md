# Reproduce the offline dataset

All commands are local and start no service. They use completed historical
game records and a fixed official evaluation binary. Run from this commit
using Python 3.12. The reference run used CPU-only Torch 2.8, one thread per
Stockfish process, two or three threads per Maia process, roughly 10 GiB
of available RAM, and no paid compute or training. Exact near-tie scores
can depend on CPU libraries, engine build and search budgets.

## Inputs

- [PGN Mentor Tal.zip](https://www.pgnmentor.com/players/Tal.zip), SHA-256
  `4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd`.
- Pre-existing Phase 5 score corpus, **train.pgn only** for v2-membership
  intersection. SHA-256
  `1db05b51ea79716c2b6a864b979433f825a333107dc2aa899c47361853ad2235`.
  [Pinned originating builder](https://github.com/p4stuckonrepeat/maia-bot/blob/62abb7f3155bd6e635150475a5c91469c3cb3f4c/research/v7_attack_corpus.py).
  That builder also materializes the older reserve; do not copy, load or
  evaluate that output. Use the already pinned train file if available.
- [Tal checkpoint](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/tal-v2-model)
  `tal-v2-79m.pt`, SHA-256
  `6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62`.
  It is the Tal-adapted **Maia3-79M** checkpoint from the unchanged parent
  offline framework, not the similarly named ChessDS assets. The matching
  policy/settings are described in [the parent provenance](../v6_independent/model-provenance.md).
- [Stockfish 17.1 Linux x86-64 AVX2](https://github.com/official-stockfish/Stockfish/releases/tag/sf_17.1),
  SHA-256 `7fecbc0b26454b62be5e3b237b58dc5666401b56e520aeb1b0bf8f53fa8f2ef3`.

```bash
python -m pip install 'torch==2.8.0+cpu' --index-url https://download.pytorch.org/whl/cpu
python -m pip install chess==1.11.2 numpy==2.3.5 requests pyyaml \
  git+https://github.com/CSSLab/maia3@1e13597c42d4858b7cfd7cfdae01e297263364b2
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
V6=research.v6_tactical_dataset
```

Set `$ARCHIVE`, `$PHASE5`, `$CHECKPOINT`, and `$SF` to those local files
(`$PHASE5` is the containing directory), and `$OUT` to an empty working
directory **outside** the checkout. The development cases may also be
reconstructed byte-for-byte without raw scores:

```bash
mkdir -p "$OUT"
cat research/v6_tactical_dataset/development/development-fixtures-*.jsonl > "$OUT/public-development.jsonl"
sha256sum "$OUT/public-development.jsonl"
# Expected f5aa32979105d1cb2a2f5526dca16dc7e62c4cb97ef10bab4f9642548e1df634
```

## Corpus, registered scores, audits

For reproducing the current frozen aggregate only, the corpus command
reconstructs both roles. Do not copy the resulting qualification rows
into training, reviewer packets, this repository, or published notes.
Future model comparisons need a fresh untouched validation set.

```bash
python -m "$V6.corpus" --archive "$ARCHIVE" --phase5 "$PHASE5" \
  --evidence research/v6_independent/evidence --out "$OUT/corpus" --games-per-role 24
python -m "$V6.extract" --corpus "$OUT/corpus/manifest.json" --book book-tal.json \
  --out "$OUT/cases" --limit-per-role 56
for role in development qualification; do
  file="$OUT/cases/$role.jsonl"
  sum=$(sha256sum "$file" | cut -d ' ' -f1)
  python -m "$V6.reference" --fixture "$file" --output "$OUT/$role.reference.jsonl" \
    --checkpoint "$CHECKPOINT" --threads 2
  python -m "$V6.adjudicate" --fixtures "$file" --fixture-sha256 "$sum" \
    --stockfish "$SF" --out "$OUT/$role-adjudication"
  python -m "$V6.metrics" --fixture "$file" --reference "$OUT/$role.reference.jsonl" \
    --adjudication "$OUT/$role-adjudication/adjudications.jsonl" --out "$OUT/$role.metrics.json"
done
python -m "$V6.position_audit" --archive "$ARCHIVE" \
  --fixtures "$OUT/cases/development.jsonl" "$OUT/cases/qualification.jsonl" \
  --out "$OUT/exact-overlap-audit.json"
```

The scorer supplies only causal board history to Maia. The independent
adjudicator sees no Maia output and cannot choose a Tal move. Registered
quotas, labels and uncertainty must not be tuned on qualification.

## Development sensitivity and human review

```bash
D="$OUT/cases/development.jsonl"
python -m "$V6.adjudicate" --fixtures "$D" --fixture-sha256 "$(sha256sum "$D" | cut -d ' ' -f1)" \
  --lo-nodes 12000 --hi-nodes 60000 --stockfish "$SF" --out "$OUT/deeper"
python -m "$V6.hard_dev" --fixtures "$D" --reference "$OUT/development.reference.jsonl" \
  --out "$OUT/hard"
H="$OUT/hard/hard-development.jsonl"
python -m "$V6.adjudicate" --fixtures "$H" --fixture-sha256 "$(sha256sum "$H" | cut -d ' ' -f1)" \
  --lo-nodes 12000 --hi-nodes 60000 --stockfish "$SF" --out "$OUT/hard-labels"
python -m "$V6.release_dev" --fixtures "$D" --reference "$OUT/development.reference.jsonl" \
  --adjudication "$OUT/development-adjudication/adjudications.jsonl" \
  --deeper "$OUT/deeper/adjudications.jsonl" --hard "$H" \
  --hard-adjudication "$OUT/hard-labels/adjudications.jsonl" --out "$OUT/public-release"
python -m "$V6.annotation_review" export --input "$D" --role development \
  --output "$OUT/blind-review" --seed local-audit --reviewers reviewer-a reviewer-b --limit 8
python -m unittest discover -s research/v6_tactical_dataset -p 'test_*.py' -v
```

The [annotation codebook](annotation.md) specifies how to distribute
the reviewer files without exposing each other's entries, and how to
compute agreement after **actual human submissions**. Blank packets
are not reviews and are not included in the repository. No server, site
or API is used by these commands.
