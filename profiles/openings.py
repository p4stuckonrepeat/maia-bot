"""Build profile-specific logits for common board layouts from the deployed weights."""
import json
from pathlib import Path

import chess

from profiles.policy import Policy


def positions(book, limit=512):
    # Frequencies select positions only. No book moves enter the selector.
    counts = {}
    for entries in book.values():
        for fen, moves in entries.items():
            counts[fen] = counts.get(fen, 0) + sum(moves.values())
    result = set()
    for fen in sorted(counts, key=counts.get, reverse=True):
        board = chess.Board(fen)
        if board.is_valid() and not board.is_game_over():
            result.add(board.fen())
        if len(result) == limit:
            break
    return sorted(result)


def build(fens, destination):
    policy = Policy()
    data = {}
    for profile in ("tal", "hiraku"):
        data[profile] = {fen.rsplit(" ", 2)[0]: policy.logits(profile, fen) for fen in fens}
    destination.write_text(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    build(positions(json.loads(Path("book-hikaru.json").read_text())), Path("opening-logits.json"))
