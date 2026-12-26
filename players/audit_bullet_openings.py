"""Compare opening coverage with and without the v18 repertoire expansion.

Run python players/audit_bullet_openings.py ARCHIVE_DIR. Group by position
and use the first history observed for each, with a fixed review budget.
"""
from collections import Counter
from hashlib import sha256
import io
import json
from pathlib import Path
import sys
from unittest.mock import patch

import chess.pgn
import numpy as np

from src.bot import Bot, History, book_key
import bullet_search


def collect(folder, repertoire):
    positions = {}
    for path in sorted(folder.glob('*.json')):
        for record in json.loads(path.read_text()):
            game_id = record['url'].split('/')[-1]
            if int(sha256(game_id.encode()).hexdigest(), 16) % 10 != 0:
                continue
            if (record['rules'], record['time_class'], record['time_control']) != ('chess', 'bullet', '60'):
                continue
            game = chess.pgn.read_game(io.StringIO(record['pgn']))
            if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
                continue
            board = game.board()
            for move in game.mainline_moves():
                if board.ply() >= 16:
                    break
                key = book_key(board)
                side = 'White' if board.turn else 'Black'
                if key in repertoire and game.headers[side].lower() == 'fabianocaruana':
                    positions.setdefault(key, (board.copy(), Counter()))[1][move] += 1
                board.push(move)
    return positions


def audit(bot, folder):
    positions = collect(folder, bot.bullet_net.continuations)
    totals = np.zeros((2, 4))
    n = 0
    for board, recorded in positions.values():
        history = History()
        for move in board.move_stack:
            history.push(move)
        remaining = bot.estimated_remaining(board.ply())
        moves, prior, raw = bot.bullet_net.policy(board, remaining, include_raw=True)
        args = bot, history, moves, prior, 45, True, raw
        with patch.object(bullet_search, 'include_repertoire', return_value=None):
            baseline = bullet_search.review(*args)
        current = bullet_search.review(*args)
        counts = np.array([recorded[m] for m in moves])
        n += counts.sum()
        for row, p in zip(totals, (baseline, current)):
            row += [counts[p == 0].sum(), counts[p.argmax()], counts @ p,
                    counts.sum() * (1 + p @ p) - 2 * counts @ p]
    if not n:
        raise ValueError('No familiar held-out opening decisions')
    print(len(positions), 'positions,', n, 'decisions')
    for label, (missing, top, sampled, brier) in zip(('v17', 'v18'), totals):
        print(f'{label} excluded {missing:g}, top matches {top:g}, '
              f'expected sampled match {sampled/n:.3%}, Brier score {brier/n:.5f}')


if __name__ == '__main__':
    player = Bot('caruana', threads=1)
    try:
        audit(player, Path(sys.argv[1]))
    finally:
        player.close()
