# Tal v13: request-lifecycle repair and completed personalization experiment

## Neural track

Same frozen DSC-150M v1 checkpoint, SHA256 66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24. Rank-4 adapters, 114,688 trainable parameters; same explicit event-labeled, game/prefix/position-separated 423/99 training/development positions as the v12 corrected pilot. Labels indicate historical Blitz/Rapid categories, not exact clocks. No Bullet data was invented. No Stockfish or other model was substituted.

This is a new initialization from the frozen checkpoint, not a resumption of the rejected 48-step run. Predeclared v13 settings: seed120012, sampler120013, lr5e-4, max192 updates / 480 training seconds. Inverse-mode-frequency intact triple sampling, human-label CE plus sequence-worst-decision loss and frozen-teacher policy/WDL preservation. Run completed **185 updates / 480.179 seconds** on CPU; budget checked between steps. Evaluation/startup time is additional. Local PyTorch2.15.0+cpu differs from production2.8.0+cpu; both baseline and trained evaluation use the same local environment.

| Development measure | Blitz baseline → trained | Rapid baseline → trained |
|---|---:|---:|
| Exact decisions |47/81 →48/81|13/18 →13/18|
| NLL, lower better |1.161088 →1.178039|0.743487 →0.719544|
| Exact 3-own-decision windows |13/63 →13/63|6/14 →6/14|
| Exact 5-own-decision windows |2/45 →2/45|3/10 →3/10|
| Exact 7-own-decision windows |0/27 →0/27|1/6 →1/6|

**Failed** the predeclared per-mode gate (NLL improvement >=.005 in every mode; no loss in exact/sequence counts). Do not cherry-pick the extra Blitz match or favorable Rapid NLL. No selected/deployable adapter exists. A research-only checkpoint retains last adapter/optimizer/RNG state; the runtime does not load it. Development data are previously used research-training games, not fresh qualification. Historical prefixes are teacher-forced; this is not autonomous plan reasoning. No clocked-game, Elo or detection claim.

## Runtime track

Recent live v12 proxy records showed abandoned requests (499) interleaved with busy failures (503). The v12 sync inference path did not observe disconnects and held the inference lock while continuing search. One deliberately abandoned Blitz request followed by a fresh request reproduced a 503 busy response (14.753s client wall time, including unlocalized transport overhead). A single pilot is not a latency distribution.

V13 uses an ASGI disconnect watcher after the complete body has been delivered. Cancellation is checked while waiting for the lock and before/after each native forward. It cannot interrupt an in-flight PyTorch forward. Exact cached answers keyed by mode, full causal history and seed bypass the inference lock. The clocked busy path returns503 instead of inventing an alphabetical move. Blitz's uncached, insufficient-clock alphabetical emergency is also withheld. This can leave the user without a suggestion when busy or nearly out of time, rather than providing a low-quality guess. It does not guarantee avoidance of time forfeits.

Active/noncancelled search uses the same model, books, depth controller, branch schedules and native time-control inputs. Bullet gets no depth/timing retuning. Its abandoned-request lifecycle may now stop unnecessary computation. The client preserves the one-arrow red/blue/green system and 100ms Bullet display fallback. Client and server version names are now13; source remains on the existing tal-v11 development branch. Hikaru and the Lichess bot runtime are untouched.

26 runtime/contract tests passed; the broader pre-emergency-fix combined run passed77 tests, followed by the updated targeted runtime suite. Five mode-training pipeline tests passed. Client: nine guide tests plus23 additional passing client checks; two v11-specific checks skipped on the v13 client. These are local automated checks, not Safari/iPhone certification. Shared changes outside Tal13 are test-harness and CI support only.

Live source is pinned by deployment. Run fresh API readiness/authenticated/proxy checks before declaring this release live. Compare queue-before.json with queue-after.json when available; do not infer general neural inference speedup from cancellation alone.

## Reproduction

Use existing dependencies and pinned checkpoint. This pilot is bounded:

```sh
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 python -m research.v13.train_personalized --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v13/mode-personalization-v1 --steps 192 --max-seconds 480
python -m unittest tests.test_v13_runtime tests.test_v13_training -v
```

Manifests and decisions are gzip-compressed in Git, with complete original histories retained. Training logs and exact reports are stored alongside. No background training job remains after completion.

## Deployment probes and startup follow-up

V13.0.0 deployment reached SUCCESS and returned readiness version13.0.0-research. Its first induced-disconnect pilot still produced503 (5.403s end-to-end). The warmed repeat returned200 with a legal native two-ply answer, 6.856s end-to-end, 2.695s measured server choice time and **0.008ms inference-lock wait**. This supports the warmed queue-lifecycle repair in one sample; it does not prove a general latency distribution. The remaining end-to-end overhead is unlocalized.

V13.0.1 adds one- and two-board Blitz warmup forwards at model initialization, before readiness and before game clocks. Book requests still perform zero model calls. No depth reduction or new weights are involved. It is intended to address first-forward initialization; a cold deployment probe is required before claiming that first-request delay is solved. Startup warmup cannot preempt an in-flight call or guarantee delivery before a game flag.

V13.0.1 deployment subsequently reached SUCCESS and readiness13.0.1-research. A first-user-request induced-disconnect probe following startup warmup returned200 for the following request: **5.947s end-to-end, 2.658s server choice, 0.011ms inference-lock wait**. It exhausted the unclocked default Blitz search allowance before completing the first full horizon and returned its evaluated root policy (depth0, 8 evaluated boards). This is an important remaining limitation: queue repair and warmup do not make all Blitz searches fast or ensure a completed two-ply horizon. The probe intentionally omitted the clock on the second request; actual clocked budgets differ. There was no fixed-depth reduction or timing-profile retune. More inference throughput work is needed, and no broad speed distribution or Elo gain is established.
