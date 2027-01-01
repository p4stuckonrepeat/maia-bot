"""Offline-only. Run from repository root with PYTHONPATH=. and a fresh output directory."""
import json
import math
import sys
from pathlib import Path

import chess
import chess.engine

from profiles import extension_play as play, toby_style
from profiles.players import repertoire
from profiles.toby import Toby

LEGAL = 'e4 e5 Nf3 d6 Bc4 Bg4 Nc3 g6'
RANK = '4r1k1/ppp1qppp/8/8/8/1Q6/PPP2PPP/3R2K1 w - - 0 23'
SMOTHER = '5r1k/ppp3pp/1q5N/8/2Q5/8/PPP2PPP/3R2K1'
CASES = {
    'legal': (LEGAL + ' Nxe5', 'Bxd1 dxe5'),
    'rank': (RANK, 'a3 h3'),
    'escape': (RANK.replace('1Q6/PPP2PPP', '1Q5P/PPP2PP1'), 'a3 c3'),
    'smother': (SMOTHER + ' b - - 0 21', 'a6 Qxf2+'),
    'queen_offer': (SMOTHER + ' w - - 0 22', 'Qg8+ Qxc7'),
    'pin_offer': (LEGAL, 'Nxe5 h3'),
    'decline': ('e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5', 'Nxf7 O-O'),
}


def position(source):
    if '/' in source:
        b = chess.Board(source)
    else:
        b = chess.Board()
        for san in source.split():
            b.push_san(san)
    assert b.is_valid()
    return b


def capture(directory, worker_dir):
    configs = json.loads(Path('profiles/alter_egos.json').read_text())
    worker = Toby(worker_dir)
    rows = []
    try:
        for key, (source, pair) in CASES.items():
            b = position(source)
            moves = list(b.legal_moves)
            for name in ('tal', 'hikaru'):
                assert not repertoire(configs[name], b), key
                base, clock, control = (60, 30, 'bullet') if name == 'hikaru' else (600, None, 'rapid')
                raw = worker.predict(b, moves, base, clock, clock, timeout=10,
                                     rating=configs[name]['rating'], control=control, increment=0)
                assert raw is not None
                rows.append(dict(key=key, name=name, moves=[m.uci() for m in moves],
                                 raw=raw, clock=clock, control=control))
    finally:
        worker.close()
    (directory/'raw.json').write_text(json.dumps(rows))


def score(directory, label):
    heads = toby_style.load_heads()
    results = {}
    for row in json.loads((directory/'raw.json').read_text()):
        key, name, clock, control = (row[k] for k in ('key', 'name', 'clock', 'control'))
        source, pair = CASES[key]
        b = position(source)
        before = b.fen(), list(b.move_stack)
        moves = list(b.legal_moves)
        assert [m.uci() for m in moves] == row['moves']
        weights = toby_style.weights(b, moves, row['raw'], clock, control, heads[name])
        selected = [b.parse_san(m) for m in pair.split()]
        for mode, ms, w in [('model', moves, weights), ('stress', selected, [.88, .12])]:
            out = play.adjust(name, b, ms, w.copy(), clock, control=control, extension=True)
            assert before == (b.fen(), b.move_stack)
            assert len(out) == len(ms) and sum(out) > 0
            assert all(math.isfinite(v) and v >= 0 and (not v or p) for v, p in zip(out, w))
            dist = {b.san(m): v/sum(out) for m, v in zip(ms, out)}
            results[f'{key}-{name}-{mode}'] = dist
            print(key, name, mode, max(dist, key=dist.get), round(dist[b.san(selected[0])], 5))
    (directory/f'{label}.json').write_text(json.dumps(results))


def reference(directory, binary):
    engine = chess.engine.SimpleEngine.popen_uci(binary)
    try:
        engine.configure({'Threads': 1, 'Hash': 16})
        results = {}
        for key, (source, pair) in CASES.items():
            b = position(source)
            extra = {'legal': ['Be6', 'd5'], 'decline': ['Bxf7+'], 'smother': ['Qxh6'],
                     'queen_offer': ['Nf7+', 'Qd4']}
            for san in pair.split() + extra.get(key, []):
                move = b.parse_san(san)
                child = b.copy()
                child.push(move)
                info = engine.analyse(child, chess.engine.Limit(nodes=100000), game=object())
                results[key+' '+san] = [str(info['score'].pov(b.turn)), child.variation_san(info['pv'][:6])]
        print(results)
        (directory/'reference.json').write_text(json.dumps(results, indent=2))
    finally:
        engine.quit()


if __name__ == '__main__':
    mode, directory, arg = sys.argv[1:]
    {'capture': capture, 'score': score, 'reference': reference}[mode](Path(directory), arg)
