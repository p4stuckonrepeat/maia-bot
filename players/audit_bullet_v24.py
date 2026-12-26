"""Replays on separate monthly Chess.com archives. See BULLET.md."""
import io
import json
import random
import sys
import time
from hashlib import sha256
from pathlib import Path
from multiprocessing import Pool

import chess.pgn
import numpy as np


def manifest(folder, historical):
    seen = {g['url'].split('/')[-1] for f in historical.glob('*.json')
            for g in json.loads(f.read_text())}
    print('historical IDs', len(seen), file=sys.stderr)
    for month, limit in [('10', 60), ('11', 60), ('12', 100)]:
        records = []
        duplicates = 0
        for path in sorted(folder.glob('*'+month+'.json')):
            for record in json.loads(path.read_text()):
                key = record['url'].split('/')[-1]
                if key in seen:
                    duplicates += 1
                    continue
                if (record['rules'] != 'chess' or record['time_control'] != '60'
                        or min(record[c]['rating'] for c in ('white','black')) < 2800):
                    continue
                seen.add(key)
                records.append((key, path.stem[:-2], record['pgn']))
        records.sort(key=lambda t: sha256(t[0].encode()).digest())
        count = 0
        for key, name, pgn in records:
            game = chess.pgn.read_game(io.StringIO(pgn))
            if (not game or game.errors or game.board().fen() != chess.STARTING_FEN
                    or len(list(game.mainline())) < 32 or any(n.clock() is None for n in game.mainline())):
                continue
            assert name in [game.headers[c].lower() for c in ('White','Black')]
            print(month, key, name)
            count += 1
            if count == limit:
                break
        print(month,len(records),duplicates,count,file=sys.stderr)


def jobs(folder, split, month):
    index = {g['url'].split('/')[-1]: g['pgn'] for path in folder.glob('*'+month+'.json')
             for g in json.loads(path.read_text())}
    for line in split.read_text().splitlines():
        m, key, name = line.split()
        if m == month:
            yield key, name, index[key]


def setup(path, mode):
    global player, History, book_key, bs, variant, tactical_balance
    sys.path.insert(0, path)
    from src.bot import Bot, History, book_key
    import bullet_search as bs
    from bullet_net import tactical_balance
    player = Bot('caruana', 1, seed=24)
    variant = mode
    if mode == 'no-plan':
        bs.intentions = lambda board: set()
    elif mode == 'no-passer':
        bs.promotion_defense = lambda b,m,w,s: w
    elif mode == 'no-conversion':
        ordinary = bs.last_pawn
        bs.last_pawn = lambda h,m,w: ordinary(h,m,w) if bs.heavy_against_pawn(h.board) else None
    elif mode not in ('full','short'):
        raise ValueError(mode)


def decision(h, seconds, actual, trace=False):
    if variant == 'short':
        recent = h.board.copy(stack=7)
        h = History(recent.root())
        for move in recent.move_stack:
            h.push(move)
    b = h.board
    start = time.perf_counter()
    moves, p, raw = player.bullet_net.policy(b, seconds/60, include_raw=True)
    known = b.ply() < 16 and book_key(b) in player.bullet_net.continuations
    layers = {}
    selected = []
    orig = {}
    def wrap(name):
        fn = getattr(bs, name)
        orig[name] = fn
        def call(*args, **kw):
            out = fn(*args, **kw)
            if name == 'evaluate':
                selected.extend(moves.index(m) for m in args[2])
                layers['value'] = out
            else:
                layers[name] = out.copy()/out.sum() if out.any() else out
            return out
        return call

    for name in ('evaluate','player_weights','adjust_exchanges','prefer_context',
                 'blend_preferences','bullet_priorities','practical_choices',
                 'follow_through','review_alternatives','guard_queen'):
        setattr(bs, name, wrap(name))
    try:
        w = bs.review(player,h,moves,p,seconds,known,raw)
    finally:
        for name, fn in orig.items():
            setattr(bs,name,fn)
    ms = 1000*(time.perf_counter()-start)
    candidates, strategic, _ = player.policy(h)
    by_move = dict(zip(candidates,strategic))
    s = np.array([by_move[m] for m in moves])
    prior = .55*p+.45*s if known else (s+.0001)**.86*(.04+p)**.32
    def san(m):
        return b.san(m)
    index = moves.index(actual)
    return dict(ply=b.ply(), sec=seconds, color='W' if b.turn else 'B', ms=ms,
                phase='opening' if b.ply()<16 else 'ending' if b.occupied.bit_count()<=12 else 'middle',
                kind='forcing' if b.is_check() or b.is_capture(actual) or b.gives_check(actual) else 'quiet',
                loss=tactical_balance(b,moves[w.argmax()])<=-3,
                actual=index, moves=[san(m) for m in moves], net=p.tolist(), strategic=s.tolist(),
                prior=(prior/prior.sum()).tolist(), final=w.tolist(), selected=selected,
                plans=[moves.index(m) for m in bs.intentions(b)], layers={k:v.tolist() for k,v in layers.items()},
                **(dict(fen=b.fen(), history=[m.uci() for m in b.move_stack[-12:]],
                        balance=[tactical_balance(b,m) for m in moves]) if trace else {}))


def replay(job):
    key, name, pgn = job
    game = chess.pgn.read_game(io.StringIO(pgn))
    h = History()
    b = h.board
    white = game.headers['White'].lower() == name
    turns = list(game.mainline())[int(not white)::2]
    rng = random.Random(key)
    start = rng.randrange(8,len(turns)-4)
    sample = {rng.randrange(8),start,start+1,start+2,len(turns)-2}
    clock = 60.
    rows = []
    for node in game.mainline():
        if b.turn == white:
            if b.ply()//2 in sample and b.legal_moves.count()>1 and clock>0:
                rows.append(dict(game=key, **decision(h,clock,node.move)))
            clock = node.clock()
        h.push(node.move)
    return rows


if __name__ == '__main__':
    if sys.argv[1] == 'trace':
        setup(str(Path(sys.argv[2]).resolve()),sys.argv[4])
        with open(sys.argv[3]) as games:
            while game := chess.pgn.read_game(games):
                h = History(game.board())
                clocks = [60.,60.]
                for node in game.mainline():
                    b = h.board
                    side = b.turn
                    if node.clock() is not None:
                        sec = clocks[side]
                        clocks[side] = node.clock()
                    else:
                        sec = min(float(game.headers['TimeControl']),60*player.estimated_remaining(b.ply()))
                    if b.legal_moves.count()>1:
                        print(json.dumps(dict(game=game.headers['Round'],
                                              **decision(h,sec,node.move,True))),flush=True)
                    h.push(node.move)
    elif sys.argv[1] == 'split':
        manifest(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        _, path, folder, split, month, mode = sys.argv
        with Pool(4,setup,(str(Path(path).resolve()),mode)) as pool:
            for rows in pool.imap(replay,jobs(Path(folder),Path(split),month)):
                for row in rows:
                    print(json.dumps(row),flush=True)
