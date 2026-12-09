# Historical tactical motifs: development expansion

```sh
python -m research.v6_tactical_dataset.expansion.motifs \
  --data <authorized-expansion-development-directory> \
  --output <new-output-directory> --quota 100
```

Reads only the separately sealed development PGN and same-folder manifest and
development membership. Checks archive and Tal book digests, exact game
membership, legal standard starts, and final board/score consistency. No
qualification PGN, qualification result, or historical reserve is an input.
Current boards at blocked plies, and prospective 16-ply windows touching
blocked positions, are skipped before motif feature extraction. Other original
gates: Tal's turn at least ply 24, at least three legal moves, not in the
original Tal book. Replaying a whole score to access an allowed later move is
not license to featurize its blocked decision positions.

- **Quiet preparation:** Original seed needs a non-checking, non-capturing,
  non-promoting move, immediate net material change below one pawn and
  immediate pressure gain below two units. The original seed observes a
  pressure gain of at least two by ply 4 **or** three by ply 8. This
  pack's durable label requires **both** on the observed legal continuation.
  Ply-16 persistence (pressure still at least two above the starting board)
  is separate. A window that stops too soon is reported separately from a
  fully observed failure. Pressure is the original attack-geometry count,
  not a proof of initiative, best defense, or player intention.
- **Defensive resource:** Original seed is in check or the opponent starts
  at pressure at least three and the move reduces it by at least two.
  This pack then requires Tal's king out of check after both 4 and 8 plies.
  Applied after check, opposition pressure must not exceed starting
  pressure at either horizon. Applied after a non-check pressure-relief seed,
  it must stay at least two below starting pressure at both horizons.
  Actor-side pressure growth of at least two at both horizons is separately
  tagged as active counterpressure, not a requirement. A historical defense
  can occur in an eventual loss.
- **Zwischenzug pattern:** Uses the unchanged original retrospective
  criterion: previous opposing capture (not en passant), Tal first gives check
  or captures on a different square, Tal later legally captures on the
  previous destination on the third or fifth ply. Where a legal immediate
  capture there was available, the corresponding alternative is exported as
  `immediate_recapture` (least immediate material exposure, then UCI).
  Otherwise this is still the specified pattern, not proof that a sensible
  recapture could have been played immediately or that delaying was uniquely
  best. If no capture appears and the game stops before ply five, the
  opportunity is censored rather than counted as a complete negative.

The underlying fixture schema keeps the original early-response shadow
alternatives. A defense can additionally have a
`legal_nonrelieving_defense_control`: a legal nonhistorical move with no
immediate pressure reduction and less than 175 cp moved-piece exposure by
the original one-recapture proxy, then chosen by minimum exposure, highest
relief, UCI. This is a comparator, not an engine assertion. For legal moves
replicated under different roles, the narrowly defined comparator takes
precedence so each move appears once.

Selection uses explicit source/outcome/color strata, deterministic SHA keyed
ordering, at most one position from a game per motif, and an independent
100-per-motif target. Overlapping positives share one case record and retain
their motif and selection memberships separately. Counts include positives
from wins, losses and draws, development censor/failure support, and both
full yield and selected totals. Selection rules do not use model or engine
scores.

These are unreviewed **machine geometry/score-pattern labels**, not human
annotations. Neither a plausible tactical motive nor objective superiority is
validated by this extraction. Human review and independently budgeted
referee comparison are separate and do not retroactively label this set.
