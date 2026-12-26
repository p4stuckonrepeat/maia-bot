"""Measure process CPU, excluding initialization, on a fixed Sicilian line."""
from copy import deepcopy
import random
import time

import numpy as np

from src.bot import Bot, History
from bullet_search import plan_replies


def probe():
    player = Bot('caruana', 1, seed=23)
    positions = []
    history = History()
    line = ('e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Bg5 e6 f4 Be7 Qf3 Qc7 '
            'O-O-O Nbd7 g4 b5 Bxf6 Nxf6 g5 Nd7 f5 Ne5 Qg3 b4 Nce2 Bb7')
    for san in line.split():
        history.push(history.board.parse_san(san))
        positions.append(deepcopy(history))
    for seconds in (30, 5, .5):
        elapsed = []
        for h in positions:
            start = time.process_time()
            move, _ = player.choose(h, clock=seconds, base=60, practice=True)
            elapsed.append(1000*(time.process_time()-start))
            assert h.board.is_legal(move)
        print(seconds, np.percentile(elapsed, [50, 95, 100]))
    rng = random.Random(23)
    count = 0
    for h in positions[:12]:
        for pair in plan_replies(player, h, rng):
            board = h.board.copy()
            board.push_uci(pair['trigger'])
            board.push_uci(pair['move'])
            count += 1
    print(count, 'legal')
    player.close()


if __name__ == '__main__':
    probe()
