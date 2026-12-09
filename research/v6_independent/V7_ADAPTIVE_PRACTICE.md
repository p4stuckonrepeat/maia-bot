# Tal v7.1 adaptive practice experiment
Forked from the verified standalone revision 1b76d28, not the later changes
to the existing preview branch. Prior preview, model files, evaluation
branches and v6 service remain untouched.

Frozen DSC-150M; exact existing Tal historical book, deterministic maximum-count
legal entry for the first 12 full moves; then native two-ply continuation.
Extend to four and six only when close contenders have >=0.65 sampled
initial reply coverage and forcing moves at root or along predicted lines.
Close corrected probability ratio <=1.4. Deeper evidence contributes at most
25% of final score; disagreement requires corroboration at four and six.
Maximum 34 nonterminal board evaluations per decision. No Stockfish in
decision path; no sacrifice bonus. The gate is heuristic, not learned or
validated. Quiet preparation may be missed; narrow reply coverage can miss
critical defenses. Deterministic book may repeat openings.

Regression tests exercise quiet equivalence to two-ply, gate coverage,
depth bound, legal probabilities, actual book lookup, and practice-only HTTP.
Temporary separate practice preview verifies actual model and authenticated
practice/review before publishing URL. No arbitrary FEN or external game
integration. Parallel 12-game matched no-book arena isolates the adaptive gate
versus the previous fixed two-ply control. Not independent human Elo
calibration, nor full book validation. No training or weight changes.
