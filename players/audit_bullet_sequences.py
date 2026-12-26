"""Measure the complete Bullet selector on recorded decisions from each game.

Run this file against each revision with the same monthly archive directory.
Use --rush to sample only turns with more than one and at most ten seconds.
"""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import random

import chess.pgn
import numpy as np

from src.bot import Bot, History, book_key, review_bullet


def decisions(folder, bucket, rush, samples=1):
    seen = set()
    for path in sorted(folder.glob('*.json')):
        for record in json.loads(path.read_text()):
            if (record['rules'], record['time_class'], record['time_control']) != ('chess', 'bullet', '60'):
                continue
            game_id = record['url'].split('/')[-1]
            if game_id in seen or int(sha256(game_id.encode()).hexdigest(), 16) % 10 != bucket:
                continue
            game = chess.pgn.read_game(io.StringIO(record['pgn']))
            if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
                continue
            seen.add(game_id)
            board = game.board()
            clock = 60.
            choices = []
            for node in game.mainline():
                if game.headers['White' if board.turn else 'Black'].lower() == 'fabianocaruana':
                    if (board.ply() >= 16 and (not rush or 1 < clock <= 10)
                            and board.legal_moves.count() > 1):
                        choices.append((len(board.move_stack), clock, node.move))
                    if node.clock() is not None:
                        clock = node.clock()
                board.push(node.move)
            rng = random.Random(record['url'])
            for _ in range(min(samples, len(choices))):
                ply, clock, move = choices.pop(rng.randrange(len(choices)))
                yield board.move_stack[:ply], clock, move


def measure(bot, history, clock, actual):
    board = history.board
    moves, prior, raw = bot.bullet_net.policy(board, clock / 60, include_raw=True)
    familiar = board.ply() < 16 and book_key(board) in bot.bullet_net.continuations
    weights = review_bullet(bot, history, moves, prior, clock, familiar, raw)
    follow = np.array([m.from_square == board.move_stack[-2].to_square for m in moves])
    i = moves.index(actual)
    return np.array([weights[i], i == weights.argmax(), weights[i] == 0,
                     1 + weights @ weights - 2 * weights[i], follow[i], weights @ follow])


def audit(folder, validation, rush, samples=1):
    player = Bot('caruana', threads=1)
    rows = []
    try:
        for moves, clock, actual in decisions(folder, int(validation), rush, samples):
            history = History()
            for move in moves:
                history.push(move)
            rows.append(measure(player, history, clock, actual))
    finally:
        player.close()
    if not rows:
        raise ValueError('No eligible decisions in archive')
    match, top, excluded, brier, actual, expected = np.mean(rows, axis=0)
    print(f'{len(rows)} decisions, expected match {match:.3%}, top match {top:.3%}, '
          f'excluded {excluded:.3%}, Brier score {brier:.5f}')
    print(f'Moving the same piece again, recorded {actual:.3%}, expected {expected:.3%}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--validation', action='store_true')
    parser.add_argument('--rush', action='store_true')
    parser.add_argument('--samples', type=int, default=1,
                        help='maximum positions per game, sampled without replacement')
    options = parser.parse_args()
    if options.samples < 1:
        parser.error('--samples must be positive')
    audit(options.folder, options.validation, options.rush, options.samples)
