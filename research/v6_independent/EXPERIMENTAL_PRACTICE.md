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
