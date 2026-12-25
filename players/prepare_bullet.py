"""Prepare one cached feature shard per monthly Chess.com archive."""
import io
import json
from pathlib import Path
import sys
import chess.pgn
import numpy as np
from src.bullet_net import FEATURES, describe


def prepare(source, dest):
    dest.mkdir(parents=True, exist_ok=True)
    for path in sorted(source.glob('*.json'), reverse=True):
        target = dest / (path.stem + '.npz')
        if target.exists():
            with np.load(target) as cache:
                if cache['x'].shape[-1] == FEATURES:
                    continue
        rows, labels, sizes, ids = [], [], [], []
        for record in json.loads(path.read_text()):
            if (record['rules'], record['time_class'], record['time_control']) != ('chess', 'bullet', '60'):
                continue
            game = chess.pgn.read_game(io.StringIO(record['pgn']))
            if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
                continue
            names = [game.headers[c].lower() for c in ('Black', 'White')]
            if 'fabianocaruana' not in names:
                continue
            side = names.index('fabianocaruana')
            board = game.board()
            clock = 60
            for node in game.mainline():
                if board.turn == side:
                    moves, features = describe(board, clock / 60)
                    if len(moves) > 1:
                        rows.append(features)
                        sizes.append(len(moves))
                        labels.append(moves.index(node.move))
                        ids.append(record['url'].split('/')[-1])
                    if node.clock() is not None:
                        clock = node.clock()
                board.push(node.move)
        if rows:
            print(path, len(set(ids)), len(rows), flush=True)
            np.savez(target, x=np.concatenate(rows).astype('float16'), y=labels, n=sizes, game=ids)


if __name__ == '__main__':
    prepare(*map(Path, sys.argv[1:]))
