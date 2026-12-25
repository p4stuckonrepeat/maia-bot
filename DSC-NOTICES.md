# ChessDS practice deployment notices

The ChessDS DSC-23M v1 network and weights are by Albert W. Hamood (ChessDS),
licensed under CC BY 4.0. This release uses the original, unmodified official
[weights and license](https://huggingface.co/ChessDS/DSC-23M/tree/62450a46b497bca3d09630290faec05b4dec3dbf).
The inference library is [chessds-dsc at its pinned v1 source](https://github.com/ChessDS/chessds-dsc/tree/291e7d85ac1e65757f91f60980edb4d973c7ce48),
GPL-3.0-or-later. The practice layer is separately available in this repository
under its AGPL-3.0 license, alongside the exact container build and dependency
specification. The API offers the source and attribution from its public root.

One shared compute model scores legal moves. Tal and Hikaru selections use their
existing recorded opening books when there is sufficient evidence. They are
not separate ChessDS checkpoints, and the shared middle/endgame policy is not
presented as reproducing either individual. The DSC policy runs without Stockfish. The separate
Caruana Bullet practice preset uses [Stockfish](https://stockfishchess.org/),
GPLv3, via UCI from the [Debian trixie package](https://packages.debian.org/trixie/stockfish). Compatibility names and preset numbers in
the wire format are not claims about the engine or rating.
