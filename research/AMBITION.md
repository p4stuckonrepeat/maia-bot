# Tal v5 — ambition and falsifiable research gates

The objective is a transferable historical-style standalone opponent, not a
claim to reconstruct a person's private thoughts or consciousness. Historical
move matching is only one part of success. All work is offline on completed
games or in autonomous standalone games, never third-party live assistance.

## Research tracks

1. **Identity beyond memorization.** Train regularized player-specific policy
   adapters with an explicitly separated generic strength/value representation.
   Compare to the frozen DSC-150M, generic grandmaster adaptation, shuffled
   player labels, and style-matched controls. Evaluate blinded style recognition
   on complete games, not just sacrifice counts.
2. **Long-horizon planning.** Compare native history, pooled features, causal
   move-token attention, recurrent latent plans and hierarchical plan prediction.
   Learn plan persistence and revision through causal auxiliary objectives:
   pawn breaks, piece rerouting, king exposure, material recovery and activity.
   Test whether plans survive unfamiliar opponent responses in standalone games.
3. **Practical compensation.** Learn from matched sacrifice/non-sacrifice and
   attack/retreat counterexamples. Use multiple engine budgets and human-game
   outcomes for uncertainty-aware compensation targets, opponent defense
   difficulty and initiative persistence. Do not equate dubious moves with style.
4. **Opponent adaptation.** Model observed behavior in standalone games
   (risk appetite, exchanges, mobility, defensive choices); compare against
   fixed style, shuffled history and strength-matched opponents. Do not use
   player identity as a shortcut. Hold entire opponents out of adaptation.
5. **Independent value.** Evaluate native and adapted WDL calibration against
   unseen outcomes and independent engine WDL, plus paired tactical, fortress,
   quiet, defensive and endgame suites. Predict uncertainty and distinguish
   likely human outcomes from objective engine scores.
6. **Novelty and generalization.** Separate tests by player, date, opening
   family, pawn structure, transpositions and motif. Include verified games
   recorded after the foundation training cutoff when obtainable. Count
   novel sound combinations and false novelty from blunders. No claims of
   zero pretraining overlap without provenance.
7. **Self-play learning.** Generate standalone games versus diverse fixed
   policies, using imitation regularization to prevent convergence toward a
   generic engine. Compare imitation-only, value-only and joint objectives
   under equal budgets. No automatic release on Elo improvement alone.

## Aspirational targets, not measured results

Historical top-1: 65–68% initial stretch; 70% longer-horizon research target
on a fixed, audited comparable corpus. Three-/five-decision matches: 900/350
initial, 1000/450 stretch, only with identical denominators. False-positive
attack rate: under 5%, stretch under 3%, with sacrifice recall noninferiority.
Unseen game value: at least 10% relative WDL Brier improvement vs baseline
as an exploratory target. Out-of-distribution imitation: at least 3 percentage
points on matched held-out suites where ground-truth player moves exist.
No material regression in defensive, endgame or tactical quality.

Before testing, preregister sample sizes, practical noninferiority margins,
confidence intervals and decision rules; use game-cluster bootstrap, paired
comparisons, multiple seeds and independent final reserves. For novel games
with no Tal move labels, use quality, coherence, blinded style discrimination,
and generalization metrics, not invented Tal accuracy. Evaluate identity
separately from Elo; compare model latency, memory and legality. Freeze hashes
and never tune against the final reserve. A failed gate preserves v4.

Status: expanded research objectives only. No model training, self-play,
or measured gains are implied by this document. The previously committed
strategic residual and benchmark scripts are initial pilots, not the complete
architecture.
