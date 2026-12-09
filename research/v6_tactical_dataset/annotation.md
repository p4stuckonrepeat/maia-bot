# Tal v6 offline chess position annotation

This protocol records **independent human chess judgments**, not an engine or
model's conclusions. Unfilled templates and synthetic tests are not votes.
An engine-adjudicated or automatically detected motif stays separate.

## Review workflow

1. A coordinator supplies a dedicated authorized fit/train, development, or
   public JSONL slice. Do not copy, read, or include qualification, test,
   screen, holdout, or sealed-reserve fixtures. Use a short pilot before
   accepting additional cases. Pick data independent of the model's misses
   alone, with routine quiet, defensive, and endgame controls too.
2. Run `python -m research.v6_tactical_dataset.annotation_review export
   --input <authorized.jsonl> --role dev --seed <private-seed> --reviewers A B
   --output <new-directory>`. The coordinator alone keeps the assignment map,
   seed, source data, and model outputs. Send each reviewer only their own
   **stage 1** directory and this codebook, not the output tree; review order
   is independently shuffled. A case file can revisit a board with different
   candidates, but there is no label identifying historical, machine, or
   comparison choice. Freeze both stage-one submissions before releasing
   the stage-two folders. Do not open the historical continuation early.
3. Independently enter one value per item and label. Replay the UCI prefix or
   use the FEN in an **offline board**. Keep notes relative to the mover.
   Do not consult each other, an engine, an online game, annotations, prior
   results, or the coordinator's map. Evidence for a definite decision is
   mandatory. No annotations are to be inferred from silence or engine output.
4. Save the original submissions privately. The coordinator records aliases,
   collection date, rubric revision, sampling protocol, conflicts of interest,
   and any independently verified expertise outside the shared packet. Do not
   claim software verifies expertise or that a file was written by a person.
   Compare the unchanged submissions before any adjudication. If needed, a
   third qualified reviewer adjudicates without replacing either raw vote or
   reading machine preferences. Keep agreed-only and adjudicated datasets
   versioned separately; never export uncertain disagreements as hard negatives.

## Values and evidence

- `yes`: The supplied board or continuation supports the code's operational
  claim. Name the relevant move, threat, resource, and timing.
- `no`: The case is applicable and evidence contradicts the claim or shows its
  defining element absent. Give a concrete board fact or line.
- `unclear`: Applicable in principle, but the permitted continuation is short,
  alternative defenses can't be adjudicated confidently, or evidence is mixed.
  Short wins, draws, resignations, or absence of a demonstrated refutation
  never make an unobserved follow-up automatically good or bad.
- `not_applicable`: The necessary trigger is absent (e.g. no committed material
  to weigh, no attack choice to defer, no preceding forcing exchange).
  Different from `no`.
- Blank means **missing**. Do not fill blanks with `no`.

In `evidence` use a brief board fact or legal variation, e.g.
“After Bf4, …Nd5 attacks the unprotected bishop and the supposed threat
does not survive.” A label does not prove intent, forced soundness, or actual
human strength. Later play identifies what happened against the **played**
reply, not what would happen against best defense.

## Stage 1: hypothetical candidate

You see the board and one possible move, not what Tal played and not any
engine/alternative ranking. Analyze at most two plausible good defenses
before making a firm judgment. Do not reference the forthcoming historical
packet. All five labels may be `not_applicable` on an ordinary move.

| Label | Decide yes when | Keep distinct from |
|---|---|---|
| `credible_defensive_reply` | On a board where the mover faces a concrete threat, the candidate meets, changes, or neutralizes that threat; name it and show the reply. | Generic retreat, unexplained material gain, or no threat. |
| `plausible_compensation` | The candidate commits real material, and at least one concrete durable resource (initiative, king exposure, mobility, coordination, lasting pawn/positional benefit) can persist against credible defenses. Give a counterline or …if accepted line. | A check alone, material that was never truly at risk, or proving objective equality. |
| `unsupported_material_risk` | A real material commitment can be accepted or consolidated against a credible reply with no concrete compensating resource; show where pressure ends. | It is possible for both risk and compensation to be unclear; disagreement is not a forced complement. |
| `appropriate_restraint` | A tempting pressure move is available, but this candidate delays or declines it for a position-specific reason (opponent resource, consolidation, improving a piece). | A quiet move by itself, or safety claimed without a threat/alternative. |
| `zwischenzug_candidate` | There is an expected immediate response in a forcing sequence, and this candidate legitimately inserts a forcing move first, addressing the original threat or recovering enough after the interruption. Name the expected response and deferral. | A random check, an unrelated king attack, or an obvious forcing move with no deferred response. |

## Stage 2: historical continuation only

You see the anonymized played continuation, up to eight plies including the
decision. Treat any model/engine claim as prohibited evidence. Evidence
unavailable because the score ends early means `unclear`, not failure.

| Label | Decide yes when |
|---|---|
| `quiet_preparation` | A non-checking, non-capturing, non-promoting move creates a concrete enabling condition for subsequent pressure, and the recorded moves link it to a threat, route, or coordination gain. |
| `initiative_transfer` | The played sequence transfers or keeps the ability to pose urgent threats, with an identifiable demand on the opponent rather than just an attractive static position. |
| `defensive_counterplay` | The mover faces a named plausible threat and the move responds while creating a concrete counter-threat, resource, or active escape. Purely passive defense is not this label. |
| `zwischenzug` | A forcing continuation visibly interposes a move before the expected reply; the historical moves corroborate the delayed transaction. A check alone is not enough. |
| `sustained_pressure` | A concrete source of pressure remains available through at least two actual opposing replies. Identify a common attacker or mechanism and those replies. Missing replies are unclear unless the already observed line refutes persistence. |
| `material_concession` | The played sequence accepts or commits a material deficit, confirmed by captures or a demonstrably available acceptance line. Record the material lost; do not infer objective soundness. A routine exchange is not enough. |

## Input, submissions, and reliability

Input fixture keys: `id, game_id, split, ply, history, fen, side, actual,
alternatives, observed`. `history` is the complete prior UCI list
from standard initial position. `ply` is zero-based history length;
`actual` is UCI and alternatives are UCI strings or objects with legal
`move`/`uci`. `observed` may be a list or an object containing
`historical_uci`, `uci_line`, `continuation`, `moves`, or `future_moves`. That line may
start with the played move or its actual reply, but must replay legally
after normalizing. Missing continuation does not invent a reply.
Irrelevant source/model fields are not exported. A fixture file that mixes
authorized and protected rows is not a permitted input.

CSV submissions keep the exact header
`item_id,label,value,evidence,notes`. JSON can use an object containing
`schema: "tal-v6-dual-human-review-v1"` and `reviews` with that same row
shape. Use separate files per stage or one JSON for both. Then run:

```
python -m research.v6_tactical_dataset.annotation_review agree \
  --assignment <coordinator-only/assignment.json> \
  --left <A-hypothetical.csv> <A-historical.csv> \
  --right <B-hypothetical.csv> <B-historical.csv> \
  --left-alias A --right-alias B --output <new-agreement.json>
```

Per-label reports give assignment denominator; submission coverage;
yes/no pair coverage; paired conflicts; all value-pair counts; raw agreement;
and separate positive and negative raw agreement (2a/(2a+b+c) and
2d/(2d+b+c)). Cohen's kappa only uses paired definite yes/no votes.
A zero denominator yields null, not zero agreement. Report the prevalence
and positive/negative agreement alongside kappa, especially if one class is
rare. Confidence intervals resample complete source-game clusters, not
candidate rows. Fewer than five paired games or ten definite pairs produces
no interval; even above those floors, small or cherry-picked samples remain
exploratory. The supplied reviewer aliases are not a credential check.
