"""Replay held-out Hikaru positions with one clock and with both clocks."""
from contextlib import closing
import json
from pathlib import Path
import sys

import chess
import numpy as np

from profiles import toby_style
from profiles.toby import Toby


def metrics(board, moves, policy, clock, head, played):
    weights = np.array(toby_style.weights(board, moves, policy, clock, "bullet", head))
    p = weights / weights.sum()
    return np.array([-np.log(p[played]), 1 - 2*p[played] + p@p, p[played], p[played]==p.max()])


def run(samples, directory):
    head = toby_style.load_heads()["hikaru"]
    pairs, times, games = [], [], []
    with closing(Toby(directory)) as net:
        for line in Path(samples).read_text().splitlines():
            row = json.loads(line)
            if row["name"] != "hikaru" or row["split"] < 8:
                continue
            b = chess.Board()
            for uci in row["moves"]:
                b.push_uci(uci)
            moves = [chess.Move.from_uci(u) for u in row["policy"]]
            played = list(row["policy"]).index(row["played"])
            clock = row["clock"]
            single = net.predict(b, moves, 60, clock, None, timeout=8)
            both = list(row["policy"].values())
            pairs.append([metrics(b,moves,p,clock,head,played) for p in (single,both)])
            times.append(clock)
            games.append(row["gid"])
    print("loss, Brier, expected sampled and top agreement, single then paired")
    for limit in [60, 20, 10, 5]:
        mask = np.array(times) <= limit
        if not mask.any():
            continue
        print(limit, mask.sum(), len(set(np.asarray(games)[mask])), np.array(pairs)[mask].mean(0))


if __name__ == "__main__":
    run(*sys.argv[1:])
