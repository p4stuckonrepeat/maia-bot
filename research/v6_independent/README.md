# Tal v6 independent offline evaluation

This is a measurement branch, not a model update or deployment.
It evaluates the actual **Tal-tuned Maia3-79M** checkpoint used by the
default v6 API backend, not the unrelated ChessDS 150M v6/v7 research.
No server starts, no client is modified, and no active games are used.

- [Benchmark report](report.md) · [Measured outputs](evidence/)
- [Runtime and API-policy mapping](model-provenance.md)
- [Reproduction commands](reproduce.md) · [Data and asset fingerprints](evidence/manifest.json)

## Scope and guardrails

1. **Historical resemblance:** replay factual scores of completed Tal
   games. Use only a known v2 test cohort screened against the exact
   training split and the 59 games in the published v2 report (plus a
   separately qualified archival source). Compare raw model, offline
   completed-review style on identical boards, and the same style plus
   original FEN book. Book-known is not out-of-book generalization.
   Report likelihood only for a valid distribution, exact and sequence
   consistency, and immediate and realized motif proxies separately.
2. **Tactics and defense:** freeze picks before evaluator adjudication.
   Use bounded 3K/15K-node adjudication at depths capped at 10/14.
   Compare raw, styled no-book and booked review; use same-board
   evaluators and distinguish primary turns from check/zwischenzug
   enrichment. A hindsight pattern or cheap pressure proxy is not a
   verified tactical annotation. Compensation needs persistent material
   deficit and decent relative evaluations at multiple horizons and
   both budgets; no unsupported bin is a pass.
3. **Repeatability:** revisit a reconstructed identical board history
   after other positions, with the original caches cleared; compare
   raw history sensitivity, deterministic completed review, and
   stochastic study/master practice. Controlled draws distinguish
   changed probabilities from a different sample of the same policy.
   No browser or live endpoint is involved.
4. **Standalone strength:** play both colors from identical fixed
   openings in complete, local games. Keep the 150/600-node Stockfish
   17.1 opponent and every referee option pinned; reset search tables
   between decisions. Quantify the anchors head-to-head (not Elo).
   The primary arm uses the original master practice rules and seeded
   stochastic choices. Optional greedy control changes only how the
   same practice distribution is decoded. Stockfish never chooses,
   vetoes or ranks Tal candidates in the arena. Treat a cap as
   unresolved, not as a draw; report score bounds and paired
   uncertainty with openings, not individual plies, as units.
5. **Leakage:** the pinned original archive is used to reconstruct
   the exact supervised fine-tuning split, independently of any
   measured model outcome. Phase5 screen/dev are already materialized
   public nonreserve roles; no final reserve was read, scored,
   copied, or fitted. The external source excludes known full score,
   first-24-ply, and likely metadata aliases against that archive.
   Some exact positions or short openings can recur. Upstream
   pretraining coverage and every previous research exposure cannot
   be certified. New checkpoints must be tested on a separate sealed
   dataset, never selected or tuned on these newly disclosed scores.

One evaluation cycle consumed only existing CPU compute. No candidate
training, remote hosts, API requests, deployment workflow, or production
artifact modifications. Classify technical reproducibility, historical
style, tactical quality and game outcomes separately rather than fold
everything into a claimed rating.
