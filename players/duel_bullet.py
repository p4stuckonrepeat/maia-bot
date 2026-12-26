"""Offline 1+0 paired games with independent revisions. Pass the baseline players/ path."""
import json
from pathlib import Path
import subprocess
import sys
import time

import chess


def serve():
    sys.path.insert(0, sys.argv[2])
    from src.bot import Bot, History
    player = Bot(sys.argv[3], 1, seed=0)
    for line in sys.stdin:
        data = json.loads(line)
        if 'seed' in data:
            player.rng.seed(data['seed'])
            h = History(chess.Board(data['fen']))
            pace = None
        for uci in data['moves']:
            h.push(h.board.parse_uci(uci))
        start = time.process_time()
        move, info = player.choose(h, clock=data['clock'], base=60, practice=True, pace=pace)
        elapsed = time.process_time()-start
        pace = info['pace']
        h.push(move)
        print(json.dumps([move.uci(), elapsed, info['think']]), flush=True)


def play(workers, seed, fen, new_white, seconds, *, game=None):
    board = chess.Board(fen)
    node = game
    if game is not None:
        for move in game.mainline_moves():
            board.push(move)
            node = node.variation(0)
    clocks = [seconds, seconds]
    costs = [[], []]
    san = []
    last = [0, 0]
    while not board.is_game_over(claim_draw=True):
        idx = int(board.turn == new_white)
        data = dict(moves=[m.uci() for m in board.move_stack[last[idx]:]], clock=clocks[idx])
        if not costs[idx]:
            data.update(seed=seed+int(board.turn), fen=fen)
        worker = workers[idx]
        print(json.dumps(data), file=worker.stdin, flush=True)
        uci, compute, think = json.loads(worker.stdout.readline())
        move = board.parse_uci(uci)
        costs[idx].append(round(compute, 4))
        clocks[idx] -= max(compute, think)
        if clocks[idx] <= 0:
            return ['flag', 1-idx, clocks, costs, san]
        san.append(board.san(move))
        board.push(move)
        if node is not None:
            node = node.add_variation(move)
            node.set_clock(clocks[idx])
        last[idx] = board.ply()-chess.Board(fen).ply()
    outcome = board.outcome(claim_draw=True)
    score = .5 if outcome.winner is None else int(outcome.winner == new_white)
    return [outcome.termination.name, score, clocks, costs, san]


if __name__ == '__main__':
    if sys.argv[1] == 'worker':
        serve()
    else:
        here = Path(__file__).resolve().parent
        workers = [subprocess.Popen([sys.executable, __file__, 'worker', str(path), name],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                   for path, name in [(Path(sys.argv[1]).resolve(), sys.argv[2]), (here, 'caruana')]]
        try:
            for seed, line, seconds in [(23, '', 60), (91, 'e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6', 55),
                                        (65, 'd4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5 Nf3 c5', 6)]:
                start = chess.Board()
                for san in line.split():
                    start.push_san(san)
                for white in (True, False):
                    print(json.dumps([seed, white, *play(workers, seed, start.fen(), white, seconds)]), flush=True)
        finally:
            for worker in workers:
                worker.stdin.close()
                worker.wait()
