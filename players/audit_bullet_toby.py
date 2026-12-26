"""Offline comparison against Toby 2.1 network-only Bullet on fixed boards."""
import random
import subprocess
import sys

import chess
import numpy as np

from pathlib import Path
from audit_bullet_choices import POSITIONS, Bot, History, bullet_search, baseline


def predictions(engine, board):
    print("position fen", board.fen(), file=engine.stdin)
    print("go wtime 8000 btime 8000", file=engine.stdin, flush=True)
    dist = {}
    for line in engine.stdout:
        if line.startswith("info string toby move "):
            parts = line.split()
            dist[parts[4]] = float(parts[8])
        elif line.startswith("bestmove"):
            if not dist:
                raise RuntimeError("No Toby Full probabilities returned")
            return dist
    raise RuntimeError("Toby stopped")


def audit(engine):
    print("uci", file=engine.stdin)
    for name, value in [("Display", "Full"), ("Time Control", "Bullet"),
                        ("Rating Source", "Lichess Bullet"), ("White Rating", 2700),
                        ("Black Rating", 2700), ("Base Time", 60), ("Increment", 0)]:
        print("setoption name", name, "value", value, file=engine.stdin)
    print("isready", file=engine.stdin, flush=True)
    for line in engine.stdout:
        if line.strip() == "readyok":
            break
    bot = Bot("caruana", 1)
    old = baseline(Path(sys.argv[2]))
    rows = []
    samples = []
    for fen in POSITIONS:
        for color in chess.COLORS:
            board = chess.Board(fen)
            board.turn = color
            if "--variants" in sys.argv:
                rng = random.Random(board.fen())
                for _ in range(4):
                    quiet = [m for m in board.legal_moves
                             if not board.is_capture(m) and not board.gives_check(m)]
                    board.push(rng.choice(quiet))
                board = chess.Board(board.fen())
            dist = predictions(engine, board)
            moves, instinct, raw = bot.bullet_net.policy(board, 8/60, include_raw=True)
            weights = old.review(bot, History(board), moves, instinct, 8, False, raw)
            target = np.array([dist.get(m.uci(), 0.) for m in moves])
            assert 0 < target.sum() < 1.02, target.sum()
            if target.sum() < .80:
                print("Skipping incomplete Toby output", board.fen(), target.sum())
                continue
            coverage = target.sum()
            target /= target.sum()
            warm = bullet_search.review(bot, History(board), moves, instinct, 8, False, raw)
            if "--fit" in sys.argv:
                ms, strategic, _ = bot.policy(History(board))
                assert moves == ms
                features = np.column_stack((np.log(strategic + .0001), np.log(raw + .0001),
                                            np.log(instinct + .01)))
                samples.append((features, target))
            target = target ** (1 / 1.2)
            target /= target.sum()
            rows.append([coverage, weights.max(), warm.max(), target.max(),
                         target[weights == 0].sum(), target[warm == 0].sum(),
                         .5 * np.abs(weights - target).sum(), .5 * np.abs(warm - target).sum()])
    print(len(rows), "positions. Mean reported mass, Caruana peak, warmed peak, Toby draw peak, excluded Toby mass before and after, TV before and after")
    print(np.mean(rows, axis=0))
    if samples:
        from scipy.optimize import minimize

        def loss(w):
            total = 0.
            for x, y in samples:
                logits = x @ w
                total += np.log(np.exp(logits).sum()) - y @ logits
            return total / len(samples) + .02 * (w @ w)

        result = minimize(loss, [.5, .5, .1], bounds=[(0, 2)] * 3)
        assert result.success, result.message
        print("Position, context and tactical coefficients", result.x)


if __name__ == "__main__":
    with subprocess.Popen([sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as engine:
        try:
            audit(engine)
        finally:
            if engine.poll() is None:
                print("quit", file=engine.stdin, flush=True)
