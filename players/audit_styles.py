"""Audit fitted heads on game-held-out, out-of-book turns only."""
import json
from pathlib import Path
import sys
import time

import chess
import numpy as np

from profiles import prepared, toby_style
from profiles.players import repertoire


def audit(rows, name, profile, head):
    bullet = name == 'hikaru'
    prepared_hits = anticipated = agreed = 0
    elapsed = []
    changes = []
    for row in rows:
        if row['name'] != name or row['split'] < 8:
            continue
        board = chess.Board()
        for uci in row['moves']:
            board.push(chess.Move.from_uci(uci))
        if repertoire(profile, board):
            continue
        moves = [chess.Move.from_uci(u) for u in row['policy']]
        p = np.asarray(list(row['policy'].values()))
        base = p**(1/1.2) if bullet else p
        base /= base.sum()
        start = time.perf_counter()
        w = np.array(toby_style.weights(board, moves, list(row['policy'].values()), row['clock'],
                                       'bullet' if bullet else 'rapid', head))
        elapsed.append((time.perf_counter()-start)*1000)
        w /= w.sum()
        idx = w.argmax()
        actual = list(row['policy']).index(row['played'])
        changes.append([base[actual], w[actual], base.argmax()!=idx, .5*np.abs(base-w).sum(),
                        base[actual]==base.max(), idx==actual, np.log(base[actual]/w[actual])])
        if bullet:
            trigger = board.pop()
            expected = prepared.anticipate(board, row['clock'])
            board.push(trigger)
            if expected and expected[0]==trigger:
                anticipated += 1
                plan = prepared.verify(board, trigger, expected[1], moves[idx], w[idx], row['clock'])
                if plan:
                    assert plan.match(board)==moves[idx]
                    prepared_hits += 1
                    agreed += int(idx==actual)
    if not changes:
        return
    print(name, len(changes), 'out of book. Sampled, top change, TV, top, NLL delta', np.mean(changes,0))
    print('adapter ms p50 p95', np.quantile(elapsed,[.5,.95]))
    if bullet:
        print('matched triggers, eligible replies, actual matches', anticipated, prepared_hits, agreed)


if __name__ == '__main__':
    excluded = set(json.loads(Path(sys.argv[2]).read_text())['tal']['excluded'])
    rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
    profiles = json.loads((Path(__file__).resolve().parents[1]/'profiles/alter_egos.json').read_text())
    for name, head in toby_style.load_heads().items():
        audit([r for r in rows if r['gid'] not in excluded], name, profiles[name], head)
