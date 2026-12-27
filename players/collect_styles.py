"""Replay a game-disjoint sample through frozen Toby. Run as python -m players.collect_styles."""
import argparse
from contextlib import closing
from hashlib import sha256
import io
import json
from pathlib import Path
import random

import chess
import chess.pgn

from profiles.toby import Toby


def games(name, paths):
    for path in paths:
        if name == 'tal':
            with open(path, encoding='utf8') as stream:
                while game := chess.pgn.read_game(stream):
                    if 'Tal, Mikhail N' in (game.headers['White'], game.headers['Black']):
                        yield game, game.headers['White'] == 'Tal, Mikhail N'
        else:
            for g in json.loads(Path(path).read_text())['games']:
                if g['time_control'] == '60' and g['rules'] == 'chess':
                    game = chess.pgn.read_game(io.StringIO(g['pgn']))
                    if 'hikaru' in (game.headers['White'].lower(), game.headers['Black'].lower()):
                        yield game, game.headers['White'].lower() == 'hikaru'


def sample(name, paths):
    rng = random.Random(417)
    pool = []
    seen = set()
    for game, side in games(name, paths):
        if game.errors or game.headers.get('SetUp') == '1':
            continue
        nodes = list(game.mainline())
        line = [n.move.uci() for n in nodes]
        gid = sha256(' '.join(line).encode()).hexdigest()[:16]
        if gid in seen:
            continue
        seen.add(gid)
        # One split per game. Games and repeated positions never cross partitions.
        split = int(gid, 16) % 10
        choices = list(range(20 + int(not side), len(line), 2))
        rng.shuffle(choices)
        for i in choices[:6]:
            clock, other = nodes[i-2].clock(), nodes[i-1].clock()
            if name == 'tal':
                clock = other = None
            if name == 'hikaru' and (clock is None or other is None):
                continue
            pool.append(dict(name=name, gid=gid, split=split, moves=line[:i],
                             clock=clock, other=other, played=line[i]))
    rng.shuffle(pool)
    print(name, len(seen), 'games', len(pool), 'candidate turns', flush=True)
    return pool


def collect(args):
    groups = [sample('tal', [args.tal]), sample('hikaru', args.hikaru)]
    if args.exclude:
        with open(args.exclude) as source:
            excluded = {json.loads(line)['gid'] for line in source}
        groups = [[row for row in group if row['gid'] not in excluded] for group in groups]
    with closing(Toby(args.toby)) as net, open(args.output, 'w') as stream:
        seen = set()
        count = 0
        for pair in zip(*groups):
            for row in pair:
                board = chess.Board()
                for uci in row['moves']:
                    board.push(chess.Move.from_uci(uci))
                key = ' '.join(board.fen().split()[:4])
                moves = list(board.legal_moves)
                if key in seen or len(moves) < 2:
                    continue
                seen.add(key)
                bullet = row['name'] == 'hikaru'
                policy = net.predict(board, moves, 60 if bullet else 600, row['clock'], row['other'],
                                     timeout=10, rating=2799 if bullet else 2695,
                                     control='bullet' if bullet else 'rapid')
                if policy is None:
                    raise RuntimeError(board.fen())
                row['policy'] = {m.uci(): p for m, p in zip(moves, policy)}
                print(json.dumps(row), file=stream, flush=True)
                count += 1
                if count % 200 == 0:
                    print(count, flush=True)
                if count >= args.turns:
                    return


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('toby')
    parser.add_argument('output')
    parser.add_argument('tal')
    parser.add_argument('hikaru', nargs='+')
    parser.add_argument('--turns', type=int, default=4800)
    parser.add_argument('--exclude', help='Exclude entire games present in an earlier turns JSONL')
    collect(parser.parse_args())
