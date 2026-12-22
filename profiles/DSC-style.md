# ChessDS practice style

The legacy profile selector operates after both opening paths. It ranks up to six
DSC-23M proposals, narrows the log-probability gap by phase and samples only
inside that pool. K is a sampling index. It does not measure centipawn loss.

The default image uses local board features. Standalone installs discover the
two verified packed files in MODEL_DIR when DSC_MAIA_PRIOR is unset. An
explicit 0 disables the optional prior. With 1, missing or unverified assets
fall back to features. The two checkpoints and Maia dependencies are optional.
The existing cache includes profile, FEN and recent history.

For each eligible move the selector adds the feature log weight and the
optional Maia log probability. It softens this adjustment when DSC has a
clear favorite. It then applies the position temperature to the joint score.
A small runner-up mixture applies only to close leads. Exact ties remain
symmetric. A singleton cannot change, even with a strong Maia preference.

Read personality_style for a non-neutral adjustment. In style_evidence,
features_evaluated distinguishes neutral features from bypasses. phase_k
is the index used for log_probability_gap. selection_temperature is the
actual sampling temperature. confidence measures policy separation, not
estimated win probability. style_version remains the client compatibility tag.

## Session calibration

Supply the same session_id UUID and session_game_number throughout a game.
The Fly image sets DSC_CP_ENGINE to /usr/games/stockfish. On an identified
game the nearest measured tier supplies phase K, temperature and runner-up
mix from calibration/pilot/settings.json. Effective targets above 2720
and requests missing either identifier keep legacy selection and return
a null blunder_budget_remaining and false blunder_fired.

Each game draws a Poisson allowance using the mean from human-stats.json.
These reference counts cover both colors. The spend schedule targets that
count for the bot alone, using half the mean post-opening plies as its
opportunities. Short games and absent eligible mistakes can leave unused
budget. The draw and position decisions live in the existing in-memory
game cache. Restart or eviction loses spend history.

After ten plies a 75 ms all-root Stockfish search supplies approximate
centipawn scores. Ordinary choices must pass phase K and lose under 150 cp.
A post-clamp draw may instead spend one unit on a 150–400 cp loss when
the best evaluation is within ±800 cp. Retries reuse the position decision.
Clock pressure scales K and temperature. No error-rate verification was run.

## Checking attacking moves

The 2720 and 3200 K anchors are 80 and 60. The former interpolation is
preserved through 2600. Clock, session and form adjustments still apply.

For multi-candidate positions with a Tal material offer or positive Hiraku
bonus, the service uses one additional DSC batch of at most ten positions.
It compares expected scores at equal reference ratings from the original
mover's perspective. The outcome head predicts human game results. It
does not establish objective tactical soundness.

A Tal offer must stay above 50% after the move and after the tested captures
that accept the offer, within six percentage points of the strongest eligible
alternative. Hiraku bonuses require above 50% and at most a 1.0-point gap.
An incomplete acceptance check, busy worker or unavailable value head removes
the affected bonus. Suppression leaves the underlying policy move eligible.
The optional Maia prior remains separate. See style_evidence.outcome_gate
for counts. The older ab_dsc_middlegame diagnostic uses raw policy logits
without the value gate. Use bench_dsc_style for the full selection path.

## Reproduction

Install profiles/requirements-dsc.txt and set DSC_MODEL_DIR to the directory
containing the pinned DSC JSON and safetensors files. Run from the repository root.

    REAL_DSC=1 python -m unittest profiles.test_dsc_native profiles.test_dsc_policy profiles.test_dsc_personality profiles.test_dsc_middlegame
    python -m profiles.bench_dsc_style --pgn Nakamura.pgn --engine stockfish

The benchmark uses tal/fidelity-100.json and the first qualifying attack
in each of 100 distinct games from the [PGN Mentor Nakamura archive](https://www.pgnmentor.com/players/Nakamura.zip).
The panels report differences in expected selector features. They do not
establish historical imitation or tactical soundness. For an independent,
stricter immediate-capture definition use profiles.ab_dsc_middlegame.

The optional engine argument runs 50 alternating-color self-play games
per target, without session or clock effects. Stockfish scores successive
positions at 5,000 nodes, clipping evaluations to ±1,000 cp. ACPL is the
mean of per-game means. The evaluator never selects a move. These shallow
estimates depend on the engine version and are unsuitable for Elo calibration.
Add --maia to evaluate the packed checkpoint pair with the Maia dependencies.

## Variance review closed

Keep Hiraku's 1.0 percentage point gate and Tal's 6.0 percentage point gate.
The 1.0 setting improved Hiraku's mean ACPL at both targets relative to 2.5.
No further tuning is planned to reverse the variance ordering.

| Target | Tal mean ACPL | Hiraku mean ACPL | Tal sample variance | Hiraku sample variance |
|---|---:|---:|---:|---:|
| 1800 | 30.40 | 32.64 | 274.47 | 392.73 |
| 3200 | 28.33 | 30.01 | 126.10 | 193.41 |

The feature-only run used 50 games per target under the protocol above.
At 1800, 13 of 31 checked Tal offers retained a bonus. At 3200, 2 of 6 did.
Retaining a bonus does not mean the move was selected. Such sparse opportunities
give the sacrifice bonus little influence over game-level variance. Higher
Hiraku variance is therefore unsurprising in this sample. The experiment
cannot establish that this ordering is inevitable or identify any platform's
fair-play signals. Treat rating calibration and move quality as separate
practice benchmarks.

## HTTP human behavior

The Fly service now imports the same TimingConfig, SessionConfig and
QualityConfig as the BOT. Bullet (including raw mode without an explicit time control)
skips both simulated waits and reports zero think_time_ms and session_pause_seconds.
Rapid /move responses apply a sampled log-normal
delay based on full legal DSC policy entropy. Timing waits are asynchronous,
release the inference worker and check for disconnects every 100 ms.
think_ms and X-Compute-Ms retain compute duration. think_time_ms is the
sampled total decision target. response_ms includes intentional waiting.

Send session_id and session_game_number consistently to enable the session
draw, fatigue, quality cooldown and existing blunder budget. Each session
admits 5–15 distinct game numbers. Its first game has no pause. The first
request for each subsequent game waits 5–40 seconds before computation.
A completed sitting returns HTTP 429 and requires a new session_id.
The API cannot observe the actual end of a game, so the pause starts when
the next game number first arrives. State is process-local and expires on
restart or cache eviction.

initial_clock_ms is an optional positive starting clock. Without it, the
first observed clock for an identified game is the pressure baseline.
Below 20% the timing distribution compresses and conditioning drops by
35 Elo. Session conditioning never exceeds effective_target, preserving
the account clamp. No additional human reference is assigned above 2720.

The old sub-150 cp filter has been removed. The new guard intervenes only
when a move loses more than 250 cp to an alternative with at least 15%
DSC policy probability, the best evaluation is at least -300 cp, and the
last five own moves contain no guard intervention. It uses the existing
bounded Stockfish evaluation and adds no searches. The deliberate budget
override remains after the guard, as requested, and is not vetoed by it.

These are experimental parameters documented in docs/human-play.md.
The BOT's 120-ply distribution measurements do not measure this DSC adapter.
DSC_HUMAN_TIMING=0 disables intentional delay for offline tests.

## Session memory

Provide both session identifiers. Without them the server has no reliable
way to associate positions with games. Reusing the same full FEN in a game
returns the stored move without advancing the plan. A later turn with the
same first four FEN fields can recall a previous plan. Both colors have
separate line histories. These caches live in process and reset on eviction
or restart. Supply the actual played positions in order. With short history
the draw check also counts previously selected child positions, so skipped
or unplayed responses can make the repetition evidence incomplete.

The optional previous_game_result field accepts win, loss or draw from the
bot's perspective. Send it on the next game's first request. The server
applies a result once per personality and new game number. Without a result
mood stays unchanged. The move response includes a memory object containing
the plan, position key, decision score and sampled duration in seconds.
When no root scores exist, material balance estimates the score. Rapid adds
the recognition delay once. Bullet continues to skip all intentional waits.

The personality YAML determines the style weights, repetition penalty and
forget probability. Two recorded lines per color are sampled for each
session and personality. A deviation leaves the fixed line and returns to
normal policy selection. The independent historical policy prior is unchanged.

Identified bullet games through tier 2720 now use bot.blunder's rating schedule
on raw policy candidates with the existing bounded evaluator. A scheduled move
bypasses style, memory corrections and the guard. Retries reuse the decision.
Bullet uses the profile's band weights and 500 cp ordinary quality threshold.
The former per-game budget is replaced for bullet. Its remaining field is null,
while blunder_fired reports the schedule outcome. Opening protection and the
±800 cp decided-position exclusion remain. Bullet still has no intentional wait.
Rapid retains its existing budget. These changes have regression coverage but
have not received a bullet distribution calibration run.
