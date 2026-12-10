# Mode-labeled Tal neural personalization: completed bounded pilot

This experiment actually trained low-rank neural adapters on the frozen DSC-150M v1 foundation. It did not modify the live API, extension, Hikaru, books or frozen checkpoint. No engine was used. The candidate failed its predeclared development gate and no deployable adapter was exported.

## Data and labels

Use accepted original **training-partition** Tal games from the pinned archive. Require a unique explicit Bullet/Blitz/Rapid/Classical word in the Event header; unknown or conflicting labels are excluded. Event category is not an exact time control: there are no invented 1+0/3+2 clocks or reconstructed thinking times. The archive yielded usable Blitz and Rapid sequences only. No Bullet or Classical training benefit is claimed.

Each game contributes nine consecutive own decisions, with full causal history. Games are deterministically split within mode before fitting. Validation excludes any opening-prefix or exact-position overlap with training. The original qualification partitions are not evaluated. This is a new development split inside previously used research training data, not untouched qualification. Foundation pretraining overlap remains unknown.

| Mode | Training positions / games | Validation positions / games |
|---|---:|---:|
| Blitz | 351 / 39 | 81 / 9 |
| Rapid | 72 / 8 | 18 / 2 |

Both encoding and model inference take the row's explicit `mode`; missing or unsupported values raise an error. This fixes the previous experiment's hardcoded-classical training/evaluation assumption in a separate new pipeline, without rewriting that old run's provenance.

## Actual optimization

- Same 603,663,000-byte DSC checkpoint, SHA-256 `66b21d7882bb3fb9737bc798e709671325838e5469ed6bfcf114b3abbcb48e24`.
- Existing rank-4 adapters on the final two transformer blocks and policy q/k projections; 114,688 trainable parameters. Foundation parameters frozen.
- 48 AdamW gradient updates, learning rate 1e-4, weight decay .02, gradient norm cap 1.
- Whole three-own-decision training blocks; inverse-mode-frequency block sampling balances the two represented modes without mixing sequence fragments.
- Human move cross entropy plus worst-decision sequence loss, policy distillation and WDL preservation from the same foundation with adapters disabled. Model remains in evaluation mode to avoid introducing dropout differences between teacher and student; gradients on adapters remain enabled.
- Seed 120012, sampler seed 120013, two CPU threads. Training took **123.681 seconds**. The predeclared limits were 48 updates / 180 seconds, checked between updates; asset download, baseline inference and final evaluation are additional.
- Local PyTorch **2.15.0+cpu**; production Docker uses 2.8.0+cpu. The same local environment evaluates both frozen baseline and candidate. This is not a production-runtime equivalence or latency claim.

## Sustained-sequence evaluation

These are historical teacher-forced predictions: every decision sees the observed historical prefix. Exact consecutive 3/5/7-own-decision windows test agreement across a sequence, but do not prove autonomous planning, sacrifice compensation or full-game strength. Overlapping windows are not independent games.

| Metric | Blitz baseline → trained | Rapid baseline → trained |
|---|---:|---:|
| Exact historical moves | 47/81 → 47/81 | 13/18 → 13/18 |
| NLL, lower is better | 1.161088 → 1.161152 | 0.743487 → 0.743367 |
| Exact 3-decision windows | 13/63 → 13/63 | 6/14 → 6/14 |
| Exact 5-decision windows | 2/45 → 2/45 | 3/10 → 3/10 |
| Exact 7-decision windows | 0/27 → 0/27 | 1/6 → 1/6 |

The gate requires every evaluated mode to improve NLL by at least .005, retain exact move agreement and all sequence counts, with at least two validation games per mode. **Failed.** No significance or Elo gain is asserted. Rapid has only two validation games; its small improvement cannot support a population claim. Training losses vary with sampled blocks and are not an independent improvement metric.

## Delivered and next limitation

New runnable pipeline, mode-label parsing, game-separated data preparation, actual gradient training, per-mode 3/5/7 sequence evaluation, compressed full manifests/decisions and the 48-update loss log are committed. Five tests passed for explicit labels, invalid context rejection, propagation into encoded native modes, consecutive same-game windows, and game/prefix/position leakage checks.

There is no continuing background job, no selected weights and no live behavior change. This very short pilot proves the corrected training path runs; it does not demonstrate improved personalization. The next justified step is a predeclared longer optimization run and broader independently labeled data, followed by untouched qualification and clocked games if development improves. Do not select only the favorable Rapid NLL number or repeatedly tune on these development sequences and call that qualification.

## Reproduce

Use existing project dependencies and the pinned DSC source. Restore the exact checkpoint/config through `research/v6_independent/foundation_assets.py`. Do not substitute another model.

```sh
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 python -m research.v12.train_personalized --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v12/mode-personalization-v1 --steps 48 --max-seconds 180
python -m unittest tests.test_v12_personalized -v
```

The program writes uncompressed manifest/decision files; committed copies are gzip-compressed to avoid repeating long histories in the tree. Standard `gzip -dc` recovers the complete original bytes. Source hashes, actual software version, seeds and frozen checkpoint identity are recorded in source-manifest.json.
