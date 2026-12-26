"""Summarize paired audit_bullet_v23 JSONL, grouping uncertainty by game."""
import json
import sys
import numpy as np


def read(path):
    with open(path) as stream:
        return {(r['game'], r['ply']): r for r in map(json.loads, stream)}


def metrics(r):
    w = np.array(r['weights'])
    p = w[r['actual']]
    return np.array([r['top'] == r['move'], w.max(), p, 1+w@w-2*p,
                     -np.log(max(p, 1e-9)), p == 0, r['loss'], r['retreat'], r['same']])


def compare(old, new):
    assert old.keys() == new.keys()
    labels = ['all', 'opening', 'quiet', 'forcing', 'ending', '<=10', '>10']
    for label in labels:
        keys = [k for k, r in old.items() if label in
                ('all', r['phase'], '<=10' if r['seconds'] <= 10 else '>10')]
        a, b = [np.stack([metrics(rows[k]) for k in keys]) for rows in (old, new)]
        games, ids = np.unique([k[0] for k in keys], return_inverse=True)
        totals = np.zeros((len(games), a.shape[1]))
        np.add.at(totals, ids, b-a)
        counts = np.bincount(ids)
        draws = np.random.default_rng(23).integers(len(games), size=(2000, len(games)))
        diff = totals[draws].sum(axis=1)/counts[draws].sum(axis=1)[:, None]
        print(label, len(keys), len(games))
        for row in [a.mean(axis=0), b.mean(axis=0), *np.percentile(diff, [2.5, 97.5], axis=0)]:
            print(' '.join(f'{v:.5f}' for v in row))


if __name__ == '__main__':
    print('top confidence agreement Brier clipped_NLL excluded loss retreat same')
    compare(*map(read, sys.argv[1:]))
