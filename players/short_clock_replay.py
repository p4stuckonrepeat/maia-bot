"""Additional 1+0 replay of clock pressure on turns outside the v41 replay."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import random
import sys

import chess
import numpy as np

from players.audit_bullet_clocks import metrics
from players.collect_styles import games
from profiles import toby_style
from profiles.toby import Toby


def positions(samples, archives):
    used = set()
    for line in Path(samples).read_text().splitlines():
        board = chess.Board()
        for uci in json.loads(line)["moves"]:
            board.push_uci(uci)
        used.add(" ".join(board.fen().split()[:4]))
    rng = random.Random(42)
    for game, side in games("hikaru", archives):
        nodes = list(game.mainline())
        key = sha256(" ".join(n.move.uci() for n in nodes).encode()).hexdigest()[:16]
        if game.errors or int(key, 16) % 10 < 8:
            continue
        indices = list(range(20 + int(not side), len(nodes), 2))
        rng.shuffle(indices)
        taken = 0
        for i in indices:
            clock, other = nodes[i-2].clock(), nodes[i-1].clock()
            if clock is None or other is None or clock > 10:
                continue
            b = nodes[i].parent.board()
            pos = " ".join(b.fen().split()[:4])
            if pos in used or b.legal_moves.count()<2:
                continue
            used.add(pos)
            yield key, b, clock, other, nodes[i].move
            taken += 1
            if taken >= 5:
                break


def compare(samples, directory, *archives):
    cases = list(positions(samples, archives))
    print(len(cases), "positions", len({c[0] for c in cases}), "games", flush=True)
    head = toby_style.load_heads()["hikaru"]
    pairs = []
    with closing(Toby(directory)) as net:
        for _, b, clock, other, played in cases:
            moves = list(b.legal_moves)
            metrics_pair = []
            for remaining in (None, other):
                p = net.predict(b, moves, 60, clock, remaining, timeout=8)
                metrics_pair.append(metrics(b,moves,p,clock,head,moves.index(played)))
            pairs.append(metrics_pair)
    print("loss, Brier, expected sampled and top agreement, single then paired")
    print(np.mean(pairs, axis=0))


if __name__ == "__main__":
    compare(*sys.argv[1:])
