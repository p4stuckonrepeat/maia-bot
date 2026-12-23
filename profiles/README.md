# Tal rapid and Hiraku bullet

Run from the repository root. This is a standalone position API. No account connection, browser overlay or automatic play. The existing bot and YAML stay unchanged. Only use in games that explicitly allow engine assistance.

## Stockfish-free local practice

Tal and Hikaru can now play using only their Maia checkpoints and legal
board rules. This is the default backend for the local practice and PGN
audit tools. The standalone service does not import the separate
Stockfish-assisted runner or start any engine subprocess.

1. Install Python 3.12 and run `python -m pip install -r profiles/requirements.txt`
   in a virtual environment.
2. Set `MODEL_DIR` to an absolute directory. Download the original
   [Tal](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/tal-model) and
   [Hikaru](https://github.com/p4stuckonrepeat/maia-bot/releases/tag/hikaru-model)
   release weights as `tal-79m.pt` and `hikaru-79m.pt` in that directory.
3. Run `python -m profiles.pack "$MODEL_DIR"`. It verifies both original
   SHA-256 digests and creates the compact weights. Neither setup nor
   gameplay requires a Stockfish installation.

Try both profiles from the opening, passing move history where you have it:

```bash
export MODEL_DIR=/absolute/path/to/packed-models
python -m profiles.practice tal --move e2e4 --move e7e5
python -m profiles.practice hiraku --move e2e4 --move e7e5
```

To actually play a solo game (SAN or UCI input), run:

```bash
python -m profiles.play tal --side white
python -m profiles.play hiraku --side black
```

The default **signature** mode starts with the selected player's Maia
probabilities. The other profile can only break a close tie among the
selected model's plausible choices. It never gives either profile an
engine evaluation, a material or mate veto, or a separately injected
blunder. The solo CLI samples from that player's plausible moves. A move
can still be wrong; model preference is not proof the human would have
played it. `--mode raw` disables the cross-profile tie-break; `--mode coached`
opts into the older material preferences and immediate-mate rules for
training. The same values are accepted as `mode` in the HTTP request.

For a faster local CPU path on a machine with at least 2 GiB available to
the process, set `MAIA_RESIDENT_FP32=1` before starting the standalone CLI or
API. It retains both checkpoints as float32 after loading. Omit it for
the lower-memory default. The older engine app and Fly settings are
unchanged.

The project's wire spelling is `hiraku`. You may pass a FEN after the
profile, with no moves for position-only review. If you also supply moves,
the FEN is the **starting** position. The legal history is replayed, and
Maia sees the final eight boards; it does not invent history for a bare FEN.

For a persistent HTTP service, bind to loopback:

```bash
python -m uvicorn profiles.practice_api:app --host 127.0.0.1 --port 8081
```

Send a request from a second terminal:

```bash
curl -sS http://127.0.0.1:8081/practice/move \
  -H 'Content-Type: application/json' \
  --data '{"personality":"tal","fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","moves":["e2e4","e7e5"]}'
```

Repeat with the real position and full move list each turn. Optional `seed`
enables repeatable Maia sampling; omit it for the top adjusted policy
choice. The result shows the raw Maia favorite, selected UCI, immediate
mode, whether it used the other profile to break a tie, history count and timing. `search_calls` is zero and
engine evaluation fields are null. `/health` distinguishes a live HTTP
process from checkpoints that have actually produced results. Set a local
`MOVE_KEY` and send `X-Move-Key` if you want request authentication.
The existing demo server's opt-in `/practice/move` also uses this selector,
but the legacy `/move`, installed userscript, Fly settings and premoves are
unchanged.

The optional coached mode favors coordinated pressure and plausible
material offers for Tal, and viable tactics, active defense and endgame
technique for Hikaru. Its rules catch immediate mate, not arbitrary forcing
sequences. The default signature mode does not apply those rules.

The audit uses Maia-only by default; `--history` uses each PGN's actual move
history. Use the same positions and options across backend comparisons.

```bash
python -m profiles.audit tal-reference.pgn hikaru-reference.pgn --history --mode signature --deterministic
REAL_MODELS=1 python -m unittest profiles.test_history profiles.test_native_style \
  profiles.test_maia_guard profiles.test_signature profiles.test_play profiles.test_practice_native_api \
  profiles.test_practice_service profiles.test_audit
```

The previous Stockfish-assisted comparator is **optional**, runnable via
`python -m profiles.offline tal "$FEN"` or audit option
`--backend stockfish-review --stockfish /path/to/stockfish`.
See [native verification](results/maia-native-smoke.md) and the separate
[earlier baseline](results/profile-first-smoke.md). This practice path is
for solo or authorized bot play and completed-game review.

## Mobile one-command deploy

Requires the two-profile-calibration branch and a Codespaces or Linux shell with Docker.

**One-time setup per session:**

    export MOVE_KEY=mykey12345
    bash scripts/setup.sh

Wait for `=== BUILD OK ===` (5-15 minutes first time, 2 min after cache).

**Start the server:**

    bash scripts/run.sh

Wait for `=== RUN OK ===`. Then check:

    curl localhost:8080/health

Expected: `{"ok": true, "posture": "rated-target", "loaded": true}`

If `loaded: false`, wait 60 seconds (model loading), retry.

**Make port public (Codespaces only):**

1. Bottom panel → Ports tab
2. Find port 8080
3. Right-click → Port Visibility → Public
4. Copy the forwarded URL

**Stop the server:**

    docker stop hiraku

**Restart without rebuilding:**

    bash scripts/run.sh

## Phone deployment

1. In Safari sign in to [Fly](https://fly.io/dashboard), choose a billed organization and check regional rates. Use a new app name. If your dashboard offers an organization access token, create a short-lived one and note the organization slug. For an existing empty app you can use its deploy token and skip the creation variable.
2. If the dashboard lacks token creation, open this branch in GitHub **Code → Codespaces → Create codespace** in Safari. In the browser terminal run `curl -L https://fly.io/install.sh | sh`, then `~/.fly/bin/flyctl auth login`, `~/.fly/bin/flyctl apps create YOUR-UNIQUE-NAME --org YOUR-SLUG` and `~/.fly/bin/flyctl tokens create deploy -a YOUR-UNIQUE-NAME`. Copy the token privately and stop the Codespace. No local build is needed.
3. In [GitHub Actions settings](https://github.com/p4stuckonrepeat/maia-bot/settings/secrets/actions) create repository secrets **FLY_API_TOKEN** and **PROFILES_MOVE_KEY**. Use an independently generated long random value for the latter. Never paste either into source. Under Variables set **PROFILES_DEPLOY** to **yes**. For automatic first-time creation only, set **PROFILES_CREATE_ORG** to the organization slug with an org token.
4. Open [fly.toml in the web editor](https://github.com/p4stuckonrepeat/maia-bot/edit/two-profile-calibration/profiles/fly.toml). Replace the placeholder name. Ashburn (iad) is the default. Choose POSTURE below. Commit to two-profile-calibration. A change to this file triggers **Deploy chess profiles** on that branch. No merge required.
5. Check [Actions](https://github.com/p4stuckonrepeat/maia-bot/actions) for the remote build and nine tests. Check Fly Machines for one shared CPU and 1 GB. After initial creation remove PROFILES_CREATE_ORG and replace the org token with an app deploy token. Set PROFILES_DEPLOY to no to prevent further deploys. A redeploy briefly interrupts service.
6. Visit https://YOUR-UNIQUE-NAME.fly.dev/health and then /docs in Safari. Use POST /precompute, Try it out, enter the X-Move-Key header and the JSON below. Repeat with /move. The first call loads weights. Health reports process liveness, model name, policy cache statistics and timing overruns. A healthy process can still have cold weights.
7. For redeployment re-enable PROFILES_DEPLOY and commit a fly.toml change. Destroy the dedicated app in Fly when finished to stop ongoing charges.

Fly's [pricing example](https://fly.io/docs/about/pricing/) is $6.70/month in Ashburn for continuous 1 GB compute. Frankfurt is $7.73 in the same example. Auto stop is off and the minimum is one. The example is not a spending cap. Allow for storage while stopped, builds, traffic and tax. Avoid dedicated IPv4, extra machines and volumes. A stopped machine needs a cold start. Keep one worker. [Fly deployment documentation](https://fly.io/docs/launch/continuous-deployment-with-github-actions/).

## Pipeline selection

Add `"pipeline_version":"maia_sample_vet"` to the request to opt in. Omitting it uses `multipv_reweight`. No rating has passed the acceptance gate. The default style stays tuned-v1.

The experimental path computes Maia log probabilities and asks an unrestricted Stockfish (Skill Level 20, UCI_LimitStrength false) for all legal roots. Tal needs reply lines and evaluations to assign its existing sacrifice weights before sampling. The shared all-root search supplies those and an unrestricted best reference, without prefiltering to the engine top five. A 100 ms bullet or 350 ms rapid all-root search can be shallow. The cp veto only bounds loss relative to this particular search. Mate scores use ±100000 adjusted by distance.

Draw up to 20 distinct candidates without replacement using the styled policy, then draw from those within K of the global best using their original weights. This second weighting concentrates probability on moves likely to enter the subset. If the subset misses every acceptable move the best sampled candidate can exceed K. X-Pipeline identifies the path. On the experimental path X-Survivors, X-K-Cp and X-Delta-Cp expose the exception. K values are hypotheses of 20 at 3200, 60 at 2720, 300 at 1800 and 400 at 1600. Smaller thresholds need not produce a monotonic Elo curve.

## API

```json
{"fen":"rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1","personality":"hiraku","target_elo":3200,"style_version":"tuned-v1"}
```

POST /move returns uci, style_version, src equal to maia, and think_ms covering server computation and pacing. X-Compute-Ms excludes pacing. POST /precompute takes the same body and caches the current position. Requests need X-Move-Key when MOVE_KEY is set. Local runs without it are open. Concurrent compute is serialized with a bounded wait, then HTTP 429. Invalid or terminal positions get 422. FEN cannot encode repetition history or the prior positions from the original UCI wrapper.

| POSTURE | Tal target → UCI | Hiraku target → UCI | Versions |
|---|---|---|---|
| demo | 2720 → 2700 or 1800 → 1800 | 3200 → 3190 or 1600 → 1600 | tuned-v1 by default, astral-v1 opt-in |
| rated-reduced | 1800 → 1800 | 1600 → 1600 | tuned-v1 |
| rated-target | 2720 → 2700 | 3200 → 3190 | tuned-v1 |

Posture only restricts allowed inputs. The API has no game or account metadata. These numbers are unverified targets. [Stockfish's FAQ](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html) describes weakening at final move choice. Sampling the analysis lines discards that choice. Changing UCI_Elo alone may have little effect. No ±50 claim follows from these settings.

## Implementation and measurements

Server-side Stockfish keeps the five lines and evaluations together with the policy, avoiding a second network round trip, a WASM download and an iOS worker. One thread, 16 MiB hash, The default requests MultiPV 5 or all legal moves if fewer. Fixed search budgets of 350 ms and 100 ms are starting assumptions. The model runs once per FEN, using every legal log probability including moves outside the old top 20. Both release assets are SHA-256 checked, converted via model.half() during build and memory mapped one profile at a time. No fallback to generic weights.

The 5,000-entry LRU separates profiles. PONDER=1 warms the FEN after the chosen move and the predicted reply if available. A different reply misses. A short PV can leave no prediction. A pending prediction can delay another request. A cached policy still requires a new search. The random delay target excludes the previous target for that profile. Actual elapsed milliseconds can repeat or exceed 800–4000 for Tal and 150–800 for Hiraku. No deadline is concealed.

Local CPU with Stockfish 17.1 and CPU Torch 2.8, using python -m profiles.benchmark, measured cold 1646 ms, fresh median 594.5 ms, peak 642 ms and hit median 102.5 ms, peak 105 ms across 12 warm positions. Prediction alone took a median 496 ms. The benchmark follows a long PV deliberately, so these hits say nothing about prediction accuracy. Sampled combined process RSS peaked at 690 MiB. Fly, full cache, network, CPU throttling and simultaneous games are unmeasured.

Build from root with the short scripts above (`bash scripts/setup.sh` then `bash scripts/run.sh`), or manually:
`docker build -f profiles/Dockerfile -t chess-hiraku .`
`docker run -d --name hiraku -e POSTURE=rated-target -e PONDER=1 -e MOVE_KEY=$MOVE_KEY -p 8080:8080 chess-hiraku`
The build runs `REAL_MODELS=1 python -m unittest -v profiles.test_service`. Benchmark with `docker run --rm chess-hiraku python -m profiles.benchmark`.

## Style protocol

The historical opening books are frequency maps, 20,616 Tal and 130,478 Hikaru positions. They do not override either sampler. Tal uses 2600/2600 conditioning, temperature 0.60 and top-p 1.0. Hiraku uses raw policy as requested. The 0.65 Tal rules sampler, 25% relative plan gate, legacy blunder guard and disabled 40 cp assist margin do not filter these lines.

There is no sacrifice_threshold scalar in config-tal.yml. The new mapping uses Guard.sacrifice and the active brilliant profile. Require a non-pawn piece taken on its destination with at least two pawns still lost after the continuation, raw probability ≥2% and best root evaluation in [−200,600]. Use the existing −30 and −150 cp floors, attacking or motif requirement for speculative offers and 0.43/0.02 chances as **multipliers**. This changes their meaning from override probabilities. Other moves keep their base weight. Attack points are 100 times bot.style._king_pressure. The resulting bonus is pawns lost × ring contacts × multiplier. Short PVs can miss sacrifices. This interpretation needs validation against the original bot.

Hiraku uses the supplied session values because hiraku.user.js was unavailable. The zone uses Chebyshev distance and 0.15 times weighted proximity. The separate evaluation function preserves the supplied material and attack curve, queen multipliers, pawn, rook and bishop values. It assumes human ranks, one leading pawn per file and the queen bonus gated at +150. These diagnostics do not enter the requested sampler.

| Parameter and evidence | Experiment and reason | Success criterion | Decision |
|---|---|---|---|
| Tal chance mapping above, original YAML and Guard | Compare the new mapping with the old selector on identical opportunities | Absolute sound and speculative acceptance errors each ≤3 pp against held-out Tal games | TEST FIRST before claiming equivalence |
| Zone 18/12/7 from supplied 40+ sessions | With ≥2 pieces multiply by 1 + 0.20 × fraction of distinct ring squares covered to reward complementary attacks | Mean distinct attacked ring squares +5% on eligible turns | TEST FIRST, astral-v1 |
| Tal static ring contacts, new baseline above | Add our checks through ply three and nearby non-pawn attackers at line end to reward follow-through | +5% relative in sacrifices maintaining at least the initial ring pressure after the reply | TEST FIRST, astral-v1 |
| Rook lifts 16/22, supplied sessions | 16/28 queenless to favor active endgame rooks | +5% relative agreement with human rook choices in queenless positions | TEST FIRST, diagnostic only |
| Storm 10 + 5 per advance, supplied sessions | ×1.25 for neighboring pawns both advanced ≥2 ranks and within one rank of each other | +5% relative agreement on held-out storm choices | TEST FIRST, diagnostic only |
| 40 cp in disabled assist | Treating 40 as a dimensionless multiplier has no calibration evidence | No supported test for that unit conversion | REJECT |

For each proposed change use 100 paired openings with colors reversed per arm, fixed opponent, matching clock and hardware, 2700 Tal or 3190 Hiraku. Record game IDs, moves, profile, version, clock losses and eligible opportunities. For diagnostic experiments compare the shadow ranking with and without only the relevant feature on held-out human positions. They cannot change actual game choices without a separate sampler proposal. Use a fixed independent deeper analysis to bin move losses into 0–20, 21–50, 51–100, 101–200 and >200 cp. Reject if total variation distance to the held-out human histogram increases over 0.01. Require a positive paired 95% lower bound for the intended improvement. Insufficient opportunities give an inconclusive result. No A/B games have been claimed.

For strength use an independently calibrated fixed opponent in the same pool and time control. Predeclare sample size and hold out openings. Include flags as losses. Export CSV with columns white,black and one pair per row with scores 1, 0.5 or 0 from the profile's perspective. Run `python -m profiles.calibrate pairs.csv 2700 2720` or substitute the actual anchor and target. The pair bootstrap assumes independent openings and a known anchor. Require the entire 95% interval within ±50 and repeat against other anchors. An uncertain anchor requires including its uncertainty. A style A/B win alone cannot certify strength.

## Provenance and reproducibility

Both assets predate this service. Download the [Tal release](https://github.com/p4stuckonrepeat/maia-bot/releases/download/tal-model/tal-79m.pt) and [Hikaru release](https://github.com/p4stuckonrepeat/maia-bot/releases/download/hikaru-model/hikaru-79m.pt) under their original names. For an independent check save [the reference Maia checkpoint](https://huggingface.co/UofTCSSLab/Maia3-79M/resolve/a107d6ceb7b298cb04ae1da4edffe2939858b894/maia3-79m.pt) as base.pt in the same directory. Run `python -m profiles.pack DIRECTORY` and `python -m profiles.provenance DIRECTORY`. The latter checks source hashes, compares all 172 tensors and verifies that the runtime weights are the exact half conversions. The reference revision identifies the comparison file. The releases do not record the original base revision or training bill.

| Profile | Release SHA-256 | Converted file and SHA-256 in this run |
|---|---|---|
| Tal | 6ad2a5cc37dbc271ad0489837f6299e9221977480a93aaf3d7bc7c5639868834 | /models/tal.half.pt · f682358b0f2b72d572cd69d0f011f3afff4f25aa408b88bc58f71f70d48304d1 |
| Hiraku | 5c9770f040872ddd4d46aca80395e28b6f9fdb72eb232a4df56c03fb1039e03c | /models/hikaru.half.pt · 1fc7c8b6eca92196da616c4a605faa076b21aa05c0ee5ba50cb82b9e7498e903 |

Tal changed 155 tensors across transformer layers 0–7 and heads. Hikaru changed 47 across layers 6–7 and heads. The release metadata records 2,430 Tal games, 78,346 training moves, 468,786 position presentations and 5.984 epochs. For Hikaru the records show 15,000 Chess.com blitz/rapid games, 613,716 moves, 1,227,348 presentations and 2.000 epochs. The [historical trainer](https://github.com/p4stuckonrepeat/maia-bot/blob/1328555bdf54dc5d44ec64bd1c52266fd88793a2/tal/train.py) uses AdamW with move cross-entropy and optional outcome loss. These are move imitation results.

## Comparing both targets

Run `python -m profiles.calibrate --pilot profiles/results` to validate and score the PGNs. Reproduce the setup with `python -m profiles.pilot tal maia_sample_vet output.pgn` for each profile and pipeline. One Ruy Lopez opening played both colors, no game clock, no artificial sleep or prediction, one thread per engine, same search time per side. The opponent uses UCI bestmove at 2700 or 3190. Slow counts include cold loads and CPU contention. No claim about time forfeits follows. Search results can vary between runs.

For calibrated games run `python -m profiles.calibrate games.csv`. The header is `target,pipeline,opening_id,anchor_id,anchor_elo,clock,pool,white,black`. Use one row per color-reversed pair for each pipeline with identical opening IDs and a single independently rated anchor per target. Include actual game clocks and forfeits. The report gives games, points, rating, absolute error, 95% interval and the ±50 decision. Fewer than 100 matched pairs, no variance or no independent anchor means no certification. The pilot has no such anchor. Do not supply a UCI setting as anchor_elo.

## Isolated playable practice board

Visit `/practice` on the existing service and enter the existing move access key once to start a new computer-opponent game, playing White against Hiraku as Black. The interface does not save the key or provide board import or analysis. All positions, legal-move rules, draws, the two 1+0 clocks, and committed computer replies are managed on the server. The isolated Hiraku selector is the frozen direct residual over the original eligible DSC pool/comparator values; no new model, no additional evaluator call, no extra machine, no client/userscript changes. The model conditioning remains the existing reference input for the legacy bullet practice profile, not a measured Elo guarantee. A practice request yields when the shared inference lock is already occupied; one practice reply is admitted at a time, so overlapping requests may still contend on the existing machine. Games are bounded and expire from memory; refreshing loses the current session token and requires a fresh standard-start game. The existing `/move`, `/precompute` and their request semantics are unchanged.
