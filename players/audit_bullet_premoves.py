"""Measure conditional coverage on seeded legal positions, not feasibility in human games."""
from collections import Counter
import random

import chess

from src.bot import Bot, History
from bullet_endings import distance, supported
from bullet_search import plan_replies


def positions(rng, pieces):
    for i in range(60):
        while True:
            board = chess.Board(None)
            for sq, symbol in zip(rng.sample(range(64), 2 + len(pieces)), 'Kk' + pieces):
                board.set_piece_at(sq, chess.Piece.from_symbol(symbol))
            board.fullmove_number = 52
            board.turn = chess.BLACK
            if board.is_valid() and not board.is_game_over():
                break
        yield board.mirror() if i % 2 else board


def audit(bot, boards):
    counts = Counter()
    for board in boards:
        plans = plan_replies(bot, History(board))
        counts['covered'] += bool(plans)
        assert len({line['trigger'] for line in plans}) == len(plans) <= 3
        for line in plans:
            before = board.copy()
            before.push_uci(line['trigger'])
            assert not before.is_game_over()
            after = before.copy()
            after.push_uci(line['move'])
            counts[line['reason']] += 1
            if supported(before):
                side = bool(before.occupied_co[chess.WHITE] & ~before.kings)
                assert bool(distance(before, side)) == bool(distance(after, side)), before.fen()
    return counts


if __name__ == '__main__':
    rng = random.Random(137)
    player = Bot('caruana', threads=1, seed=2)
    try:
        for pieces in ('Q', 'R', 'P', 'p', 'Pp', 'RrP'):
            print(pieces, audit(player, positions(rng, pieces)), flush=True)
    finally:
        player.close()
