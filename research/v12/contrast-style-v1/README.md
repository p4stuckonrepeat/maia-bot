# Tal-specific move-policy research: fixed contrastive candidate, rejected

No live API, extension, foundation weights, book, Hikaru personality, Bullet selector or search-depth controller was changed. The candidate artifact is disabled. No Stockfish was used.

## Research basis

McIlroy-Young et al., *Learning Models of Individual Behavior in Chess* (KDD 2022), study individual move prediction through personalization of a human-trained model. This supports evaluating player-specific decisions rather than treating an attack frequency as identity. Their reported results are not results for this project or for DSC-150M.
https://www.cs.toronto.edu/~ashton/pubs/maia-individual-kdd2022.pdf

Tang et al., *Maia-2* (NeurIPS 2024), condition human move prediction on skill. This motivates explicit conditioning and separate evaluation cohorts, but does not validate our frozen DSC model, substitute its weights, or establish a Tal-specific clock model.
https://proceedings.neurips.cc/paper_files/paper/2024/hash/250190819ff1dda47cd23cecc0c5a69b-Abstract-Conference.html

Jonathan Speelman's first-hand Tal essay emphasizes initiative and sacrifice. That is qualitative design context, not a numerical sacrifice quota or evidence that rewarding exposed pieces reproduces Tal.
https://en.chessbase.com/newsroom/post/speelman-agony-129

## Existing project evidence

The existing v10 historical style residual is disabled. The prior neural adaptation did not meet its export gate. The existing published mode-context pilot has encouraging historical Blitz alignment but did not establish stronger complete-game play. None of those candidates was silently re-enabled.

## New experiment

Fit one paired logistic preference model using actual Tal versus opponent move features within completed original-training games. Deterministically select at most 600 games, use plies 24–99, regularization .05, and cap per-move logit adjustments at .15. These parameters were written to the manifest before fitting, and were not tuned after either evaluation. Of the 600 selected games, 584 contributed 12,630 paired decisions. Tal wins, losses and draws are included.

Features use the existing 42 phase-specific move descriptors. A 150-iteration L-BFGS ceiling was imposed and the optimizer reported success. No foundation predictions or weights were trained. The learned residual multiplies existing move probabilities by bounded factors and renormalizes; Bullet and one-hot proved wins are unchanged. This tests a small feature-layer hypothesis, not a new neural personality or proof of strategic reasoning.

Important confound: opponents have different positions, objectives and strengths. Contrasting their actual move features can therefore learn position/strength differences rather than personal style. Several descriptors are geometric proxies, not verified tactic detectors. The result below is a reason to reject the candidate, not conceal this limitation.

## Results

| Cohort | Decisions / games | Baseline exact | Candidate exact | Baseline NLL | Candidate NLL |
|---|---:|---:|---:|---:|---:|
| Existing development search outputs | 60 / 10 | 40 | 40 | 1.106611 | 1.101558 |
| Previously published Blitz native priors | 48 / 8 | 31 | 31 | 0.842707 | 0.847962 |
| Previously published Rapid native priors | 6 / 1 | 5 | 5 | 0.473193 | 0.463159 |

NLL is negative log likelihood; lower is better. The development change is -0.005053 nats, game-bootstrap 95% interval [-0.010691, +0.000569]. All 60 selected moves remained unchanged. Three-decision exact windows stayed 10/39 and five-decision windows 2/19.

Blitz changes one selected move without improving exact matches; NLL worsens by +0.005256, interval [+0.000911, +0.010297]. Three-decision windows remain 6/32 and five-decision windows 2/16. Rapid changes no moves; one game cannot estimate population uncertainty, so no interval is reported.

Training overlap with both evaluation cohorts is explicitly excluded (zero overlapping training game IDs). Both cohorts were previously exposed research data. The first uses cached full-v11 search outputs; the second uses cached native mode-conditioned priors. They are different experiments and must not be pooled as a single current-v12 result. No fresh qualification labels, live API comparisons or clocked games were consumed. Foundation pretraining overlap remains unknown. No Elo or detector-risk claim follows.

## Decision and next step

Reject this candidate: no exact-move or sequence gain, and degraded Blitz move likelihood. Keep live v12 unchanged. Do not select only the small favorable Rapid cohort or retune on the published Blitz outcomes.

The next substantive research direction is game-separated neural personalization with explicit event/mode metadata and sustained-sequence objectives. The prior training path hardcodes classical context; a mixed-mode claim would require correcting that pipeline and labeling its data first. Existing architecture/weights should remain the frozen comparison, and no new training result exists from this pass. More attack bonuses are not a substitute for that evidence.

## Reproduction and tests

From the existing dependency environment:

```sh
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 python -m research.v12.contrast_style
OMP_NUM_THREADS=2 MKL_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 python -m research.v12.contrast_modes
python -m unittest tests.test_v12_contrast_style -v
```

Six tests passed: Bullet identity, proved-win identity, zero-weight identity, normalized legal probabilities and bounded relative correction, preserved board/history, and invalid-input rejection. No new runtime dependency was introduced; NumPy/SciPy are existing offline research dependencies. Raw distributions, frozen parameter manifest, fitted artifact and secondary report are retained alongside this report.
