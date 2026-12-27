"""Generate opening statistics from a Gaby SCID export. See ALTER-EGO.md."""
from collections import Counter, defaultdict
from itertools import islice
import json
from pathlib import Path
import sys

import chess
import chess.pgn

# Prime years from gaby.sbc. FIDE annual mean supersedes the estimate when available.
PROFILES = {"tal": ("Tal, Mikhail N", 1958, 2695), "hikaru": ("Nakamura, Hikaru", 2015, 2799)}


def compile_book(positions):
    book = {}
    for key, (games, counts) in positions.items():
        total = sum(counts.values())
        if games < 2:
            continue
        choices = {uci: round(w / total, 10) for uci, w in counts.items()
                   if games < 20 or w >= total * .05}
        if choices:
            book[key] = [games, choices]
    return book


def build(stream):
    indexes = {tag: defaultdict(lambda: [0, Counter()]) for tag in PROFILES}
    stats = {tag: Counter() for tag in PROFILES}
    while game := chess.pgn.read_game(stream):
        if game.errors or game.headers.get("SetUp") == "1" or not game.next():
            continue
        year = int(game.headers["Date"][:4].replace("?", "0"))
        for color, field in ((chess.WHITE, "White"), (chess.BLACK, "Black")):
            for tag, (name, peak, _) in PROFILES.items():
                if game.headers[field] != name or year > peak:
                    continue
                stats[tag][field] += 1
                stats[tag][game.headers["GabyPart"]] += 1
                board = chess.Board()
                weight = .5 ** ((peak - year) / 3) if year else 1.
                for move in islice(game.mainline_moves(), 40):
                    if board.turn == color:
                        key = " ".join(board.fen().split()[:4])
                        row = indexes[tag][key]
                        row[0] += 1
                        row[1][move.uci()] += weight
                    board.push(move)
    return {tag: dict(name=name, year=year, rating=rating, games=stats[tag],
                      book=compile_book(indexes[tag]))
            for tag, (name, year, rating) in PROFILES.items()}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as stream:
        result = build(stream)
    for tag, profile in result.items():
        print(tag, profile['games'], len(profile['book']), profile['book'][chess.STARTING_FEN[:-4]])
    dest = Path(__file__).resolve().parents[1] / "profiles" / "alter_egos.json"
    dest.write_text(json.dumps(result, sort_keys=True, separators=(',', ':')) + '\n')
