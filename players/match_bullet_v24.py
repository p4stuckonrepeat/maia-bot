"""Four fixed openings, two seeds and reversed colors. Output clocked PGNs."""
from multiprocessing import Pool
from pathlib import Path
import subprocess
import sys

import chess.pgn
from duel_bullet import play


OPENINGS = ('e4 e5 Nf3 Nc6 Bc4 Bc5',
            'e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6',
            'd4 Nf6 c4 e6 Nc3 Bb4 e3 O-O',
            'c4 e5 Nc3 Nf6 g3 d5')


def batch(index):
    root = Path(__file__).resolve().parent
    revision = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    seeds = {24: (241, 397), 25: (251, 419)}[revision]
    workers = [subprocess.Popen([sys.executable, '-B', str(root / 'duel_bullet.py'),
                                'worker', str(path), 'caruana'],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
               for path in [Path(sys.argv[1]).resolve(),root]]
    try:
        games = []
        for seed in seeds:
            for white in (True,False):
                number = index*4+len(games)+1
                game = chess.pgn.Game()
                names = [f'Caruana Bullet v{v}' for v in (revision-1, revision)]
                game.headers.update(Event=f'Bullet v{revision} offline paired practice', Site='Local',
                                    Round=str(number), White=names[white], Black=names[not white],
                                    Seed=str(seed), TimeControl='60')
                board = chess.Board()
                node = game
                for token in OPENINGS[index].split():
                    node = node.add_variation(board.push_san(token))
                reason, score, clocks, costs, san = play(workers,seed,chess.STARTING_FEN,white,60,game=game)
                game.headers['Termination'] = reason
                game.headers['Result'] = '1/2-1/2' if score == .5 else '1-0' if bool(score) == white else '0-1'
                games.append(str(game))
                print(number,score,reason,len(san),file=sys.stderr,flush=True)
        return '\n\n'.join(games)
    finally:
        for worker in workers:
            worker.stdin.close()
            worker.wait()


if __name__ == '__main__':
    with Pool(4) as pool:
        print('\n\n'.join(pool.map(batch, range(4))))
