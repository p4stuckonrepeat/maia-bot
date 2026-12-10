# Actual v11 extension/API clock integration

The only target of this patch is the extension and Railway HTTP API. The
separate Lichess benchmark was interrupted when the user corrected the scope.
No bot/, config-tal.yml, Hikaru personality, book or model was changed here.

## Deployed runtime audit, before this patch

Railway project7b6c0dbb-2a9a-4758-9f53-01fdbbdf39e3, production environment
25533c5f-9c1c-4cb8-9a15-01ce29c388ad, service
adbe3063-2a3b-4e7a-868a-8aca743936c0. Domain:
https://tal-v72-opponent-production.up.railway.app

Before this patch it was pinned to76a7f8b48b05c1625a4db3018d344401f058fb1c,
Dockerfile.v11, entry point uvicorn tal.v11_api:build --factory, version11.0.3.
It constructs Tal11 once using DSC-150M. Lichess bot/main.py and config-tal.yml
are not used. Prior engine removal and neural-search recovery affected only
that Lichess path. The earlier v11 mating proofs and v11 adaptive search do
belong to this API. Tests of one path do not establish another path's strength.

The API had no clock field or subscription to an authoritative game clock.
GET /analyze accepts a FEN/mode; POST /analyze and /study carry causal history.
Sessions hold a board/mode/history, not remaining time or increment.

## Eight speed findings

1. Local CPU medians before patch, same fixed midgame: Bullet book0.000363s,
   searched0.328482s; Blitz book0.000438s, searched2.838808s;
   Rapid book0.000337s, searched3.040311s; Classical book0.000522s,
   searched12.351168s. Five book samples and two midgame samples/mode.
   These are not Railway/GitHub-runner or phone HTTP timings. The policy book
   made zero forwards. Before lookup: API validation/history replay, immediate
   move check, up-to-two-second inference lock wait; policy cache/history key,
   immediate move check and then historical book. Lock wait was unnecessary.
2. build -> load_practice -> foundation_loader.load -> DSC weights/config once
   per process. Model load measured1.949380s locally. New games/moves reuse it.
   Runtime checkpoint is /app/dsc/dsc-150m-v1.safetensors, baked into the image.
3. Native single-board torch forward0.336553s and0.302754s locally. Midgame
   forward calls: Bullet1, Blitz7, Rapid5, Classical12. Batched calls are not
   board counts. This varies with position, conditioning and completed horizons.
   No remote runner forward telemetry was available; these are local hooks.
4. Docker CMD runs one long-lived Uvicorn process. No restart between moves or
   games. Deployment/restart creates a new process and reloads the model.
5. Extension local book/sole-move/mate paths bypass HTTP entirely. API policy
   book bypassed neural calls already, but waited on inference lock. New API
   shortcut returns before that lock. Safety proofs never invoke the network.
6. New board histories/PositionInput and token encoding are built per inference;
   required causal inputs are not cached blindly across positions. Model,
   checkpoint config, torch thread settings and book JSON are startup objects,
   not reloaded per move. No per-move process or model constructor was found.
7. Checkpoint source is HuggingFace ChessDS/DSC-150M resolve/v1, fetched by
   foundation_assets.py at image build,603,663,000 bytes. It is not a secret,
   release asset, mounted volume or committed weights. A distinct Docker layer
   now caches the exact model asset independently of application COPY changes.
8. The engine-assisted historical fixture is archival, not a valid engine-free
   comparison opponent. The frozen engine-free config remains the legacy
   Lichess comparison baseline; it is a DIFFERENT Tal-79M model and must not
   silently serve as the DSC API baseline. The running v11 source snapshot is
   the appropriate API comparison control. No cross-model Elo comparison ran.

## New clock contract and effort allocation

POST /analyze or /study accepts optional clock:
{"remaining_ms":600000,"increment_ms":5000,"age_ms":0}.
Both remaining and increment are required; missing clock stays unknown. GET and
old clients remain compatible. This is a client snapshot, not an API-owned
live clock. The extension requires a side-labelled clock node plus explicit
increment metadata or a parsable numeric time-control label. Missing or
ambiguous data is omitted. DOM selectors are unit-tested but not validated
against every current website layout; automatic acquisition can be unavailable.

For fullmove f: moves_left=max(12,50-f). After snapshot age, reserve is
max(.25,min(2,.015*remaining)); usable=max(0,remaining-reserve).
fair_share=usable/moves_left+.8*increment.
stall=min(.25*usable,3*fair_share).
Target=fair_share*(.4+1.6*complexity)*lognormal(0,.25), bounded by stall.
Complexity uses legal-move count and legal check/capture density, not a new
scoring/tactics detector. No fixed per-mode time constant is used when a clock
is supplied. Existing native mode conditioning and depth ceilings remain.
Rapid/Classical clocked search permits256 evaluated boards so the old93-board
ceiling cannot automatically prevent the full six-ply horizon.

Checks occur before and after each native batch. A completed root prior is
retained even if that root call crosses the deadline; incomplete deeper work
is discarded. The existing last complete horizon remains the fallback. Low
clock avoids inference and uses a legal, bounded-proof fallback. Under lock
contention a clocked request returns an explicit non-neural fallback rather
than waiting two seconds unconditionally. These emergency fallbacks can be
weaker; this is the intentional clock-safety tradeoff.

An in-flight forward cannot be preempted by this synchronous design. There
can be one-forward overshoot, plus bounded safety/serialization and network
latency. Therefore this is hard checking BETWEEN calls, not an OS-enforced
whole-request deadline, and never-forfeit is NOT guaranteed. Missing clock
retains legacy study budgets. No artificial server delay is added: the noisy
target governs effort, while this advisory extension does not submit moves.

## Measured clocked API-policy samples after patch

One local sample/control on the SAME fixed midgame; not complete games or an
Elo test, no phone/network time. Mode only conditions the native network; the
clock fields determine the time budget.

| Clock | Seconds | Completed depth | Evaluated boards |
|---|---:|---:|---:|
|1+0|0.2251|0|1|
|3+2|2.4848|2|13|
|5+3|2.9142|2|13|
|10+0|3.3264|2|13|
|15+10|2.8360|2|13|

A separate sharp-position15+10 probe completed depth6,84 boards,14.2093s.
This establishes execution of six ply on one real-network position, not an
Elo gain, optimal effort calibration or historical Tal fidelity. Raw before /
after observations are preserved. No200-per-side Elo suite or move-class
accuracy distribution is available for this API patch. No neural weights
were trained, swapped or promoted. The failed training adapter remains absent.
