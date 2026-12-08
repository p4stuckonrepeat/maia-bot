# Tal v6 — Live vs Research Integration

This document is the contract for how research gains reach the live API.
It exists because the current live endpoint and the v6 research adapters are
**not the same model**.

## Current truth (verified 2026-12-08)

| Track | Branch / path | Backbone | What “v6” means | Status |
|-------|---------------|----------|-----------------|--------|
| **Live API** | `live-tal-v6-api` · `tal/v6_api.py` | Maia-3 79M + Tal **v2** checkpoint | Runtime classical + `tal_plan` reweighting (“v6 spirit”) | Deployed |
| **Research adapters** | `tal-v6-strategic-cognition` · `research/v6_internal.py` | DSC-150M + rank-4 LoRA on final block(s) | Learned internal residuals | Offline pilot only |

The live health string historically reported
`tal-v2-blocks-2 + classical/tal_plan style (v6 spirit)`.
That is accurate for the *style layer*, not for a trained v6 adapter.

## Why a direct swap is forbidden

1. **Different foundation.** Maia-3 and DSC-150M do not share weights or IO.
2. **Pilot budget.** The internal LoRA pilot used a 64/16 game split and is
   marked “Development only / No release approval” in research docs.
3. **No production loader.** Live API had no path to load LoRA or DSC assets.
4. **Safety.** Shipping an unvalidated pilot would break the running service
   and could degrade play quality.

## Promotion gates (must all pass)

A research candidate may become the live backend only when **all** of the
following are true and recorded:

1. **Provenance** — train/dev/reserve digests frozen; no tuning against the
   final reserve; foundation overlap disclosed as unknown where applicable.
2. **Non-inferiority** — vs the frozen live baseline (currently Maia+v2+style)
   on defensive, endgame, and tactical quality (paired, game-cluster bootstrap).
3. **Style identity** — blinded or quantitative style metrics on held-out
   complete games; false-positive attack rate not worse than agreed margin.
4. **Standalone games** — legality, completion, repetition under control;
   no live third-party assistance during evaluation.
5. **Artifact** — a versioned release (e.g. GitHub Release `tal-v6-adapter-…`)
   containing only the approved weights + SHA-256 + config, not the pilot
   development artifact.
6. **Loader + health** — live API can load the artifact behind
   `TAL_BACKEND=dsc_adapter` (or successor) and reports the real model id.
7. **Rollback** — `TAL_BACKEND=maia_v2_style` remains the default and is
   one-env-var away if gates fail in production.

Failed gates keep the current live backend. No automatic promotion from CI.

## Backend selection (live API)

Environment:

| Variable | Values | Default |
|----------|--------|---------|
| `TAL_BACKEND` | `maia_v2_style` \| `dsc_adapter` | `maia_v2_style` |
| `TAL_CHECKPOINT` | path to Maia-side `.pt` | `candidate.pt` |
| `TAL_ASSETS` | directory with verified DSC-150M pair | unset |
| `TAL_ADAPTER` | path to approved LoRA/adapter `.pt` | unset |

- `maia_v2_style` — current production path (always available if checkpoint exists).
- `dsc_adapter` — requires verified DSC assets **and** an approved adapter
  artifact. If either is missing, the process **refuses to start** rather than
  silently falling back (so misconfiguration is obvious).

Health `/health` always reports:

- `backend` — active backend id
- `model` — human-readable description matching the real weights
- `adapter_loaded` — boolean
- `promotion_status` — `production` | `research_only` | `not_configured`

## Integration roadmap

### Phase 1 (this change) — scaffolding

- [x] Document architecture and gates (this file)
- [x] Backend selection via `TAL_BACKEND`
- [x] Truthful health reporting
- [x] Hard fail if `dsc_adapter` requested without approved assets
- [ ] Keep default `maia_v2_style` so the running live URL stays valid

### Phase 2 — research → artifact pipeline

- [ ] Define release checklist script (digests, metrics, SHA)
- [ ] Publish only gate-passing adapters as GitHub Releases
- [ ] Workflow input to pin a specific adapter release tag

### Phase 3 — dual-run and cutover

- [ ] Optional shadow mode: same FEN to both backends, log divergence
- [ ] Cutover only after Phase 2 artifact + human approval
- [ ] Keep Maia path as permanent rollback

## Explicit non-goals

- Loading the 64-game internal pilot into production.
- Claiming the live endpoint is “the v6 research model” while it is still
  Maia+v2+style.
- Auto-promoting any research CI success into live traffic.

## Related files

- Live: `tal/v6_api.py`, `.github/workflows/tal-v6-api.yml`
- Research: `research/V6.md`, `research/v6_internal.py`, `server.py` (DSC standalone)
