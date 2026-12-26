"""Fit an odds correction relative to the position policy on training games."""
import math
from pathlib import Path
import sys

from audit_bullet_v23 import games
from src.bot import Bot, History
from bullet_plans import intentions


def examples(bot, folder):
    for bucket in range(2, 10):
        for _, game in games(folder, bucket):
            board = game.board()
            for move in game.mainline_moves():
                if game.headers['White' if board.turn else 'Black'].lower() == 'fabianocaruana':
                    plans = intentions(board)
                    if plans:
                        recent = board.copy(stack=6)
                        h = History(recent.root())
                        for ply in recent.move_stack:
                            h.push(ply)
                        moves, p, _ = bot.policy(h)
                        yield sum(p[moves.index(m)] for m in plans), move in plans
                board.push(move)


if __name__ == '__main__':
    data = list(examples(Bot('caruana', 1), Path(sys.argv[1])))
    print(len(data), sum(y for x, y in data), sum(x for x, y in data))
    for beta in (-.5, 0, .2, .4, .6, .8, 1):
        print(beta, sum(math.log1p(x*math.expm1(beta)) - beta*y for x, y in data))
