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
