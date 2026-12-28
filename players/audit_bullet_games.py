"""Generate preset self-play or score PGNs against a 1+0 reference sample.

The score is an offline proxy. Only the archive has Chess.com accuracies.
See ALTER-EGO.md for the sampling, engine settings and limitations.
"""
import argparse
from contextlib import ExitStack
import io
import json
import math
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import numpy as np


def generate(path, count, seed):
    from profiles.players import BULLET_REVISION, Players

    with ExitStack() as stack:
        players = Players(stack)
        stream = stack.enter_context(path.open('x'))
        for index in range(count):
            random.seed(seed + index)
            board = chess.Board()
            clocks = [60., 60.]
            game = chess.pgn.Game()
            name = f'Hikaru v{BULLET_REVISION}'
            game.headers.update(Event='Local 1+0 self-play, simulated turn budgets', Site='Local',
                                Round=str(index + 1), TimeControl='60+0', White=name, Black=name)
            node = game
            while not board.is_game_over(claim_draw=True) and board.ply() < 400:
                side = board.turn
                move, info = players.pick('hiraku', board, control='bullet', base=60,
                                          clock=clocks[side], opponent_clock=clocks[not side])
                if move not in board.legal_moves:
                    raise ValueError(f'Illegal move at {board.fen()}')
                clocks[side] -= info['think']
                node = node.add_variation(move)
                node.set_clock(clocks[side])
                board.push(move)
            game.headers['Result'] = board.result(claim_draw=True)
            print(game, file=stream, end='\n\n', flush=True)
            print(index + 1, board.ply(), game.headers['Result'], flush=True)


def accuracy(engine, game, depth):
    """Mean of per-move accuracy estimates, in White, Black order."""
    board = game.board()
    if game.errors or board.fen() != chess.STARTING_FEN:
        raise ValueError('Expected an intact game from the starting position')

    def win_percent():
        if board.is_checkmate():
            cp = -1000 if board.turn else 1000
        elif board.is_game_over():
            cp = 0
        else:
            result = engine.analyse(board, chess.engine.Limit(depth=depth), game=game)
            cp = result['score'].white().score(mate_score=10000)
        return 100 / (1 + math.exp(-.00368208 * max(-1000, min(1000, cp))))

    values = [[], []]
    before = win_percent()
    for move in game.mainline_moves():
        side = board.turn
        board.push(move)
        after = win_percent()
        loss = max(0., (before - after) * (1 if side else -1))
        values[not side].append(max(0., min(100., 103.1668 * math.exp(-.04354 * loss) - 3.1668)))
        before = after
    return [round(sum(v) / len(v), 2) if v else None for v in values]


def reference(engine, paths, count, depth):
    rows = [g for path in paths for g in json.loads(path.read_text())['games']
            if g['time_control'] == '60' and g['rules'] == 'chess' and 'accuracies' in g
            and any(g[side]['result'] == 'win' for side in ('white', 'black'))]
    if not rows:
        raise ValueError('No scored decisive 1+0 games')
    random.Random(47).shuffle(rows)
    low = 0
    sample = []
    for index, row in enumerate(rows):
        winner = 'white' if row['white']['result'] == 'win' else 'black'
        low += row['accuracies'][winner] < 80
        if index < count:
            game = chess.pgn.read_game(io.StringIO(row['pgn']))
            sample.append(accuracy(engine, game, depth)[winner == 'black'])
    cutoff = float(np.quantile(sample, low / len(rows)))
    print('Archive below 80', low, 'of', len(rows), 'proxy sample', len(sample),
          'equivalent percentile cutoff', round(cutoff, 3))
    return cutoff


def report(engine, path, depth, cutoff):
    winners = []
    with path.open() as stream:
        while game := chess.pgn.read_game(stream):
            result = game.headers['Result']
            if game.errors or game.end().board().result(claim_draw=True) != result:
                raise ValueError(f'Corrupt self-play round {game.headers["Round"]}')
            pair = accuracy(engine, game, depth)
            print(path, game.headers['Round'], result, *pair, flush=True)
            if result in ('1-0', '0-1'):
                winners.append(pair[result == '0-1'])
    if winners:
        print(path, 'decisive', len(winners), 'median winner proxy', np.median(winners))
        if cutoff is not None:
            print('Below reference cutoff', sum(x < cutoff for x in winners))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    play = modes.add_parser('play')
    play.add_argument('output', type=Path)
    play.add_argument('--games', type=int, default=10)
    play.add_argument('--seed', type=int, default=4700)
    score = modes.add_parser('score')
    score.add_argument('pgn', type=Path, nargs='+')
    score.add_argument('--stockfish', default='stockfish')
    score.add_argument('--depth', type=int, default=9)
    score.add_argument('--archive', type=Path, nargs='+')
    score.add_argument('--sample', type=int, default=80)
    args = parser.parse_args()
    if args.mode == 'play':
        if args.games < 1:
            parser.error('--games must be positive')
        generate(args.output, args.games, args.seed)
        return
    if args.sample < 1 or args.depth < 1:
        parser.error('--sample and --depth must be positive')
    with chess.engine.SimpleEngine.popen_uci(args.stockfish) as engine:
        cutoff = reference(engine, args.archive, args.sample, args.depth) if args.archive else None
        for path in args.pgn:
            report(engine, path, args.depth, cutoff)


if __name__ == '__main__':
    main()
