"""Compile legal prefixes from the CC0 lichess-org/chess-openings TSVs.

Use a directory containing a.tsv through e.tsv from revision
48a8c0e733facfdc9a3723fe882e51ec28014074 as the sole argument.
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import chess


def build(directory: Path) -> dict[str, Counter]:
    """Count the number of named lines continuing with each move."""
    book = defaultdict(Counter)
    for letter in "abcde":
        with (directory / f"{letter}.tsv").open(encoding="utf-8") as source:
            for row in csv.DictReader(source, delimiter="\t"):
                board = chess.Board()
                for token in row["pgn"].split():
                    if token.endswith("."):
                        continue
                    key = board.fen().rsplit(" ", 2)[0]
                    move = board.push_san(token)
                    book[key][move.uci()] += 1
                    if board.ply() >= 24:
                        break
    return book


if __name__ == "__main__":
    print(json.dumps(build(Path(sys.argv[1])), sort_keys=True, separators=(",", ":")))
