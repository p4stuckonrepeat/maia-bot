# Tal v16 offline personality pilots

Production remains on v15.1. These experiments measure agreement with recorded
moves and probabilities assigned to those moves. They do not measure perceived
humanness, Elo, or the behavior of an autonomous game played with the candidate.

| Pilot | Sample | Exact moves, baseline → candidate | Change in mean negative log likelihood |
|---|---:|---:|---:|
| Rapid, historical Tal | 90 positions, 10 games | 61 → 61 | −0.0053 nats |
| Bullet, modern elite, below 10 seconds | 212 positions, 47 games | 58 → 59 | −0.1049 nats |

A negative likelihood change means the recorded move received more probability.
Rapid averages across games. Bullet averages across decisions and exact
agreement declined for two of the three held-out players. Both cleared the
pilot criteria, but neither result is a release gate.

## Rapid

Freeze the existing DSC-150M weights. Train a small bounded nonlinear residual
on their legal move probabilities and existing phase-dependent move features.
Hold out a whole game per fit and exclude shared positions and opening
prefixes. This tests a narrower change than the v14 sequence adapter.
Use the archive's explicit event labels. True historical clock settings and
foundation training overlap remain unknown, and the archive was used in earlier
research. Confirm on independent games and test complete game decisions before
using this in the live Rapid search.

## Bullet

Start from the v15.1 clock-emergency prior. Train a small residual using legal
move geometry and the clock reading from the player's previous move. Use
positions after move eight and a positive clock of 10 seconds or less. Hold
out a player per fit and deduplicate complete move sequences. This tests whether
a cheap classifier can model modern time pressure without an extra DSC
forward. It does not impute Bullet games to Tal. Evaluate across more players
and clock controls, and check latency and tactical error rates before promotion.

The input comes from the official [Chess.com Published Data API](https://www.chess.com/news/view/published-data-api).
From each monthly archive below, keep the first 50 rated standard Bullet games
whose PGN has a clock annotation, using the API's published array order. Save
each filtered array as `<username>.json` in the input directory. No raw PGNs
are distributed here.

- [Hikaru, November 2026](https://api.chess.com/pub/player/hikaru/games/2026/11)
- [penguingm1, November 2026](https://api.chess.com/pub/player/penguingm1/games/2026/11)
- [Daniel Naroditsky, September 2025](https://api.chess.com/pub/player/danielnaroditsky/games/2025/09)
- [Nihal Sarin, November 2026](https://api.chess.com/pub/player/nihalsarin/games/2026/11) had no eligible games.

Related work: [Learning Models of Individual Behavior in Chess](https://www.cs.toronto.edu/~ashton/pubs/maia-individual-kdd2022.pdf),
[Maia-2](https://proceedings.neurips.cc/paper_files/paper/2024/hash/250190819ff1dda47cd23cecc0c5a69b-Abstract-Conference.html),
the [Tal archive](../v11/assets/README.md), and the [v14 sequence pilot](../v14/README.md).

```sh
python -m research.v16.rapid_personality --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v16/rapid-pilot.json
python -m research.v16.bullet_personality --archive /path/to/filtered-archives --output research/v16/bullet-pilot.json
```

## Personality routing

Target profile for v16 research:

| Mode | Personality target | Evidence |
|---|---|---|
| Bullet | Existing clock-aware Bullet experiment | Modern clock-annotated Bullet |
| Blitz | Hikaru | Learn move preferences from Hikaru Bullet and measure transfer on separate, later Hikaru Blitz games |
| Rapid | Tal | Explicitly labeled archival Rapid games |
| Classical | Tal | Historical Tal game scores, with event and clock metadata limits documented separately |

The Hikaru archive collector caches each public month and can resume without
re-fetching completed months. The transfer pilot uses one deterministic
post-opening decision per game. Games before the cutoff provide Bullet
training; actual Blitz games at or after the cutoff provide evaluation.
The adapter receives move and board features with no Bullet clock or other
time-control input. Evaluation adds it to the native model conditioned on Blitz.
The native Blitz root baseline isolates the transfer effect. This is not a
full search, clock-allocation, or strength test.

```sh
python -m research.v16.hikaru_archive /path/to/local/archive
python -m research.v16.hikaru_blitz --archive /path/to/local/archive --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v16/hikaru-blitz-pilot.json
```

The published index returned 156 months, all downloaded successfully. The local
cache contains 21,178 standard Bullet games and 47,662 standard Blitz games.
After cutoff, deduplication, and position selection, 20,048 Bullet games
contributed one position each. On the 48 later Blitz games, exact matches
stayed at 32 and mean negative log likelihood worsened from 0.9600 to 0.9954.
This Bullet-only adapter was not promoted. A follow-up should compare
Hikaru Blitz-only training against Bullet pretraining followed by Blitz
fine-tuning, using a fresh chronologically separated Blitz holdout.

### Bullet pretraining with Blitz fine-tuning

The next comparison uses native Blitz predictions to train the calibration
stage. It compares four arms on the same positions: native Blitz, Bullet
pretraining alone, Blitz training from scratch, and Bullet pretraining
followed by Blitz fine-tuning. The two Blitz-trained arms use the same
192 games, optimizer schedule, and legal-move features.

The calibration set is July–September 2026. A separate October-or-later
set contains 96 games and excludes the 48 previously evaluated games.
Training excludes matching held-out board positions. Each game contributes
one deterministic post-opening decision. Intervals use a paired bootstrap
across the sampled games against the native policy. This evaluation
does not measure full search or interactive play.

```sh
python -m research.v16.hikaru_blitz_calibration --archive /path/to/local/archive --checkpoint /path/to/dsc-150m-v1.safetensors --output research/v16/hikaru-blitz-calibration.json
```

| Arm | Exact moves / 96 | Mean negative log likelihood |
|---|---:|---:|
| Native Blitz | 63 | 0.9863 |
| Bullet only | 62 | 1.0126 |
| Blitz only | 62 | 0.9840 |
| Bullet then Blitz | 63 | 1.0066 |

Fine-tuning recovered one exact match from the Bullet-only model, but the
pretrained arm still gave the recorded moves less probability than native
Blitz. Its paired 95% interval against native Blitz was +0.0023 to +0.0390 nats.
Blitz-only training was statistically inconclusive. Keep the native policy
and evaluate the Bullet data under its own clock instead of rolling this
transfer candidate into Blitz.

## Release routing

The v16 mixed-personality client uses Hikaru for Bullet and Tal for the other
modes. This release uses the Bullet data in Bullet, separately from the
failed Blitz transfer experiment. A compact client-side Hikaru book handles
common openings. The backend uses the full existing Hikaru repertoire and a
bounded move preference layer fitted on the public Bullet archive. The
extension and backend retain the existing tactical checks and prepared reply
validation. Rapid stays on the v15.1 Tal policy.

```sh
python -m research.v16.export_hikaru_bullet --archive /path/to/local/archive --output tal/hikaru_bullet_style.json
```
