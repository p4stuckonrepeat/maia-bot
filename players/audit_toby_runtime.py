"""Compare two local Toby worker directories using the same fixed middlegames."""
import argparse
from time import perf_counter

import chess
import numpy as np

from audit_bullet_choices import POSITIONS
from profiles.toby import Toby


def measure(directory):
    worker = Toby(directory)
    policies = []
    elapsed = []
    try:
        for fen in POSITIONS:
            for color in chess.COLORS:
                board = chess.Board(fen)
                board.turn = color
                moves = list(board.legal_moves)
                start = perf_counter()
                values = worker.predict(board, moves, 60, 30, 35, timeout=10)
                elapsed.append((perf_counter() - start) * 1000)
                if values is None:
                    raise RuntimeError(f"No valid distribution for {board.fen()}")
                policies.append(np.array(values))
    finally:
        worker.close()
    print(directory, "worker ms median/p95/max", np.percentile(elapsed, [50, 95, 100]))
    return policies


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original")
    parser.add_argument("optimized")
    args = parser.parse_args()
    pairs = list(zip(measure(args.original), measure(args.optimized), strict=True))
    distances = [.5 * np.abs(a - b).sum() for a, b in pairs]
    print("Matching favorites", sum(a.argmax() == b.argmax() for a, b in pairs), "of", len(pairs))
    print("Total variation mean/max", np.mean(distances), max(distances))
