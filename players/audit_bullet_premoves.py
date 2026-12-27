"""Measure conditional coverage on seeded legal positions, not feasibility in human games."""
from collections import Counter
import random
from time import perf_counter

import chess

from src.bot import Bot, History
from bullet_endings import distance, supported
from bullet_search import extend_replies, plan_replies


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
    def replay(board, plans, depth):
        assert len({line['trigger'] for line in plans}) == len(plans) <= 3
        longest = depth
        for line in plans:
            assert depth < 3 and not board.is_game_over()
            before = board.copy()
            before.push_uci(line['trigger'])
            assert not before.is_game_over()
            after = before.copy()
            after.push_uci(line['move'])
            counts['replies'] += 1
            if supported(before):
                side = bool(before.occupied_co[chess.WHITE] & ~before.kings)
                assert bool(distance(before, side)) == bool(distance(after, side)), before.fen()
            longest = max(longest, replay(after, line.get('next', []), depth + 1))
        return longest

    elapsed = 0.
    for board in boards:
        history = History(board)
        plans = plan_replies(bot, history)
        start = perf_counter()
        extend_replies(history, plans, 3)
        elapsed += perf_counter() - start
        length = replay(board, plans, 0)
        counts['covered'] += length > 0
        counts['two_or_more'] += length >= 2
        counts['three'] += length == 3
    counts['total_extension_ms'] = round(1000 * elapsed)
    return counts


if __name__ == '__main__':
    rng = random.Random(137)
    player = Bot('caruana', threads=1, seed=2)
    try:
        for pieces in ('Q', 'R', 'P', 'p', 'Pp', 'RrP'):
            print(pieces, audit(player, positions(rng, pieces)), flush=True)
    finally:
        player.close()
