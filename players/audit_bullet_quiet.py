"""Reconstruct moves from the holdout and check tactical exposure and reversals."""
import io
import json
from pathlib import Path
import sys

import chess.pgn
import numpy as np

from audit_bullet_v24 import jobs
from src.bullet_net import tactical_balance
from src.practice_rules import quiet_return


def load(path):
    with open(path) as source:
        return {(r['game'], r['ply']): r for r in map(json.loads, source)}


def audit(folder, split, old, new):
    assert old.keys() == new.keys()
    totals = []
    changed = []
    for key, name, pgn in jobs(folder, split, '12'):
        game = chess.pgn.read_game(io.StringIO(pgn))
        board = game.board()
        for node in game.mainline():
            index = (key, board.ply())
            if index in old:
                a, b = old[index], new[index]
                assert a['moves'] == b['moves']
                w = np.array([a['final'], b['final']])
                moves = [board.parse_san(m) for m in a['moves']]
                risk = np.array([bool(p) and tactical_balance(board, m) <= -3
                                 for m, p in zip(moves, w.max(axis=0))])
                back = np.array([quiet_return(board, m) for m in moves])
                totals.append([*(w @ risk), *(w @ back), *risk[w.argmax(axis=1)]])
                if not np.allclose(*w):
                    actual = a['actual']
                    changed.append((w[1, actual]-w[0, actual], index, a['sec'],
                                    a['moves'][actual], w[:, actual], board.fen()))
            board.push(node.move)
    assert len(totals) == len(old)
    print(len(changed), 'changed among', len(old))
    print('Risk, reversal, favorite risk in pairs', np.mean(totals, axis=0))
    for example in sorted(changed)[:3] + sorted(changed)[-3:]:
        print(example)


if __name__ == '__main__':
    audit(Path(sys.argv[1]), Path('analysis/bullet-v25-split.txt'), load(sys.argv[2]), load(sys.argv[3]))
