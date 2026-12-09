# Tal DSC experimental standalone practice

This branch is an experimental opponent, not a production release. The
frozen official DSC-150M v1 is the provisional foundation. The two
trained readouts compare geometry/native WDL versus geometry/WDL plus
the frozen neural representation. Viability supervision uses the
verified development release at 54e04b8b466d8d717f623fead37d443dbc803089;
entire grouped fold 0 is excluded from fitting. No Stockfish evaluation
is queried during a Tal decision. A fixed, bounded 0.5-nat adjustment
within the native top four preserves their total mass. Outside probabilities
are unchanged (outside candidates may still become argmax after adjustment).
Terminal children retain the original distribution. No compensation boost,
artificial aggression, random decoding or new opening book.

The workflow trains the two readouts, reports held-out discrimination
and registered pair preferences, then runs 48 new standalone games
against the exact 2400/9600-node opponents and pairs them against the
already verified original DSC games. This is exploratory validation on
previously used starts, not sealed qualification. Reject claims of
improvement unless both game results and independent historical tests
support them. The candidate artifact is for isolated practice testing,
not a new validated Tal version.

## Local terminal practice

On a Linux machine from this branch, create a Python 3.12 virtual
environment and install the pinned packages in the workflow. Obtain the
official verified weights with:

```sh
python -m research.v6_independent.foundation_assets ./dsc --fetch
python -m research.v6_independent.experimental_opponent practice --checkpoint ./dsc/dsc-150m-v1.safetensors --arm native --color white
```

This plays the frozen native control immediately. For the unvalidated
experimental readout, download the completed training artifact
`experimental-practice-readouts` from Actions and use:

```sh
python -m research.v6_independent.experimental_opponent practice --checkpoint ./dsc/dsc-150m-v1.safetensors --head ./experimental-readouts.json --arm latent --color white --pgn ./practice.pgn
```

The client starts its own standard game, accepts legal SAN/UCI moves
only, and can save the completed PGN. No server, FEN import, browser
extension, external-game integration or deployment changes. Existing
weights and qualification partitions remain untouched. Local practice
requires the model assets, compatible Python packages, and enough CPU
memory for the model. The actual training/arena results must be checked
before claiming an improvement.

## Results and quick local launch

Run 48371720084 completed all 48 planned games. At 2,400 nodes, native DSC scored 2W/5D/5L, geometry 3W/4D/5L and latent 1W/4D/5L/2 caps. At 9,600 nodes, native scored 0W/2D/10L, geometry 0W/3D/8L/1 cap, latent 0W/4D/7L/1 cap. Neither experimental variant is a qualified improvement; the lower and upper score bounds and six-opening uncertainty prevent a clear winner. A new local practice launcher pins the exact trained readout artifact 16317797823 and official DSC files. From the repository root on Linux with Python 3.12 and authenticated GitHub CLI, use:

```sh
bash research/v6_independent/play-local.sh latent white
```

Use `geometry` or `native` in place of `latent`, and `black` for the other color. The script creates an isolated environment, downloads approximately 604 MB of model weights plus Python dependencies, verifies hashes, and saves local PGNs. The readout is fetched from an expiring Actions artifact; if unavailable, fail closed. No server or remote deployment is created. The smoke workflow verifies actual CLI interactions and legal PGN replay; it is not final qualification.
