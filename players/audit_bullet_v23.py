"""Paired Bullet audit on adjacent decisions. Run with PYTHONPATH=players."""
import io
import json
import random
import sys
import time
from hashlib import sha256
from pathlib import Path

import chess.pgn
import numpy as np

from src.bot import Bot, History, book_key, review_bullet
from practice_rules import quiet_return
from bullet_net import tactical_balance


def games(folder, bucket):
    seen = set()
    for path in sorted(folder.glob('*.json')):
        for record in json.loads(path.read_text()):
            key = record['url'].split('/')[-1]
            if key in seen or int(sha256(key.encode()).hexdigest(), 16) % 10 != bucket:
                continue
            if (record['rules'], record['time_class'], record['time_control']) != ('chess', 'bullet', '60'):
                continue
            game = chess.pgn.read_game(io.StringIO(record['pgn']))
            if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
                continue
            seen.add(key)
            yield key, game


def replay(bot, key, game):
    h = History()
    board = h.board
    white = game.headers['White'].lower() == 'fabianocaruana'
    nodes = list(game.mainline())[int(not white)::2]
    rng = random.Random(key)
    start = rng.randrange(8, max(9, len(nodes)-2))
    sample = {rng.randrange(8), start, start+1, start+2, len(nodes)-2}
    clock = 60.
    for node in game.mainline():
        if board.turn == white:
            if board.ply()//2 in sample and board.legal_moves.count() > 1:
                begin = time.perf_counter()
                moves, p, raw = bot.bullet_net.policy(board, clock/60, include_raw=True)
                known = board.ply() < 16 and book_key(board) in bot.bullet_net.continuations
                w = review_bullet(bot, h, moves, p, clock, known, raw)
                ms = (time.perf_counter()-begin)*1000
                i = moves.index(node.move)
                top = moves[w.argmax()]
                phase = ('opening' if board.ply()<16 else 'ending' if board.occupied.bit_count()<=12
                         else 'forcing' if board.is_check() or board.is_capture(top) or board.gives_check(top)
                         else 'quiet')
                yield dict(game=key, ply=board.ply(), seconds=clock, phase=phase, ms=ms,
                           actual=i, weights=w.tolist(), top=top.uci(), move=node.move.uci(),
                           loss=int(tactical_balance(board, top)<=-3), retreat=int(quiet_return(board, top)),
                           same=int(board.ply()>=2 and top.from_square==board.move_stack[-2].to_square))
            if node.clock() is not None:
                clock = node.clock()
        h.push(node.move)


if __name__ == '__main__':
    player = Bot('caruana', 1, seed=23)
    for key, game in games(Path(sys.argv[1]), int(sys.argv[2])):
        for row in replay(player, key, game):
            print(json.dumps(row), flush=True)
