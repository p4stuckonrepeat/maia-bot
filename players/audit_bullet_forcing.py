"""Checking mates from the last three plies of Caruana wins, training bucket 2.

Run with this script's directory on PYTHONPATH. A separate target players/
directory can be supplied before importing bot to score another revision.
"""
from pathlib import Path
import sys

import chess
import numpy as np


def wins(folder):
    from audit_bullet_v23 import games
    for key, game in games(folder, 2):
        board = game.end().board()
        if not board.is_checkmate() or len(board.move_stack) < 3:
            continue
        for _ in range(3):
            board.pop()
        if game.headers['White' if board.turn else 'Black'].lower() != 'fabianocaruana':
            continue
        # FEN-only test. Use an exhaustive last-ply oracle for each defense.
        if board.occupied.bit_count() < 6:
            continue
        solutions = []
        for move in board.legal_moves:
            if not board.gives_check(move):
                continue
            board.push(move)
            replies = list(board.legal_moves)
            if 0 < len(replies) <= 3 and all(has_finish(board, m) for m in replies):
                solutions.append(move)
            board.pop()
        if solutions:
            yield key, chess.Board(board.fen()), solutions


def has_finish(board, reply):
    child = board.copy(stack=False)
    child.push(reply)
    for move in child.legal_moves:
        child.push(move)
        mate = child.is_checkmate()
        child.pop()
        if mate:
            return True
    return False


if __name__ == '__main__':
    sys.path.insert(0, sys.argv[2])
    from src.bot import Bot, History, review_bullet
    bot = Bot('caruana', 1)
    cases = list(wins(Path(sys.argv[1])))
    for seconds in (30, 2):
        rows = []
        for key, b, targets in cases:
            moves, p, raw = bot.bullet_net.policy(b, seconds/60, include_raw=True)
            w = review_bullet(bot, History(b), moves, p, seconds, False, raw)
            rows.append((moves[w.argmax()] in targets, sum(w[moves.index(m)] for m in targets)))
        print(seconds, len(rows), np.mean(rows, axis=0))
