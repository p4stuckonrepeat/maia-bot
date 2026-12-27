"""Fresh Tal games outside the original replay, also excluded from the prior."""
from contextlib import closing
import json
from pathlib import Path
import sys

import chess

from .collect_styles import sample
from profiles.toby import Toby


def confirm(toby, pgn, previous, priors, output):
    seen = set()
    counts = {}
    exclude = set(json.loads(Path(priors).read_text())['tal']['excluded'])
    for line in Path(previous).read_text().splitlines():
        r = json.loads(line)
        exclude.add(r['gid'])
        b = chess.Board()
        for uci in r['moves']:
            b.push(chess.Move.from_uci(uci))
        seen.add(' '.join(b.fen().split()[:4]))
    rows = sample('tal', [pgn])
    with closing(Toby(toby)) as net, open(output,'w') as stream:
        for row in rows:
            key = row['gid']
            if row['split'] < 8 or key in exclude or counts.get(key, 0) >= 2:
                continue
            b = chess.Board()
            for uci in row['moves']:
                b.push(chess.Move.from_uci(uci))
            fen = ' '.join(b.fen().split()[:4])
            moves = list(b.legal_moves)
            if fen in seen or len(moves) < 2:
                continue
            p = net.predict(b, moves, 600, None, None, timeout=10, rating=2695, control='rapid')
            if p is None:
                raise RuntimeError(fen)
            row['policy'] = {m.uci(): v for m,v in zip(moves,p)}
            print(json.dumps(row),file=stream,flush=True)
            counts[key] = counts.get(key,0)+1
            seen.add(fen)
    print(len(counts), 'fresh Tal games', sum(counts.values()), 'turns')


if __name__ == '__main__':
    confirm(*sys.argv[1:])
