"""Build profile-specific logits for common board layouts from the deployed weights."""
import random
from functools import lru_cache
import json
from pathlib import Path

import chess



def positions(book, limit=512):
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
    from profiles.policy import Policy
    policy = Policy()
    data = {}
    for profile in ("tal", "hiraku"):
        data[profile] = {fen.rsplit(" ", 2)[0]: policy.logits(profile, fen) for fen in fens}
    destination.write_text(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    build(positions(json.loads(Path("book-hikaru.json").read_text())), Path("opening-logits.json"))


@lru_cache(maxsize=2)
def repertoire(profile):
    name = "hikaru" if profile == "hiraku" else profile
    return json.loads((Path(__file__).resolve().parents[1] / f"book-{name}.json").read_text())


def sample_line(profile, board, seed):
    book = repertoire(profile)
    probe = board.copy(stack=False)
    line = {}
    for _ in range(10):
        key = probe.fen().rsplit(" ", 2)[0]
        moves = book["white" if probe.turn else "black"].get(key, {})
        legal = [u for u in moves if chess.Move.from_uci(u) in probe.legal_moves]
        if not legal or key in line:
            break
        rng = random.Random(seed + key)
        line[key] = rng.choices(legal, weights=[moves[u] for u in legal])[0]
        probe.push_uci(line[key])
    return line
