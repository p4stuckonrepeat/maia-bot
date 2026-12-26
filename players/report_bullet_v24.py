"""Paired, game-clustered comparisons of audit_bullet_v24 JSONL rows."""
from collections import defaultdict
import json
import sys

import numpy as np


def metrics(row, name='final'):
    w = np.asarray(row[name])
    actual = row['actual']
    p = w[actual]
    top = w.argmax() == actual
    return np.array([1+w@w-2*p,-np.log(max(p,1e-6)),top,p,w.max(),p==0,p if not top else 0.])


def interval(pairs):
    games = defaultdict(list)
    for a,b in pairs:
        games[a['game']].append(metrics(b)-metrics(a))
    sizes = np.array([len(g) for g in games.values()])
    totals = np.array([np.sum(g,axis=0) for g in games.values()])
    sample = np.random.default_rng(24).integers(len(games),size=(5000,len(games)))
    means = totals[sample].sum(axis=1)/sizes[sample].sum(axis=1)[:,None]
    return np.quantile(means,[.025,.975],axis=0)


def report(left,right):
    pairs = list(zip(left,right,strict=True))
    for a,b in pairs:
        for key in ('game','ply','actual','moves','sec'):
            assert a[key] == b[key]
    print('Brier NLL top sampled confidence excluded nonfavorite')
    for key in ('strategic','net','prior'):
        print(key,np.mean([metrics(r,key) for r in right],axis=0).round(5))
    groups = {'all':lambda r:True,
              'quiet middle':lambda r:r['phase']=='middle' and r['kind']=='quiet',
              'quiet':lambda r:r['kind']=='quiet','forcing':lambda r:r['kind']=='forcing',
              'opening':lambda r:r['phase']=='opening','middle':lambda r:r['phase']=='middle',
              'ending':lambda r:r['phase']=='ending','white':lambda r:r['color']=='W',
              'black':lambda r:r['color']=='B','<=10':lambda r:r['sec']<=10,
              '10-30':lambda r:10<r['sec']<=30,'>30':lambda r:r['sec']>30}
    for group,include in groups.items():
        subset = [(a,b) for a,b in pairs if include(a)]
        if not subset:
            continue
        print(group,len(subset),len({a['game'] for a,b in subset}))
        for rows in zip(*subset):
            print(np.mean([metrics(r) for r in rows],axis=0).round(5))
        print('95%',interval(subset).round(5))
    for rows in (left,right):
        for low,high in [(0,.4),(.4,.6),(.6,.8),(.8,1.01)]:
            selected = [metrics(r) for r in rows if low<=max(r['final'])<high]
            if selected:
                print(low,len(selected),np.mean(selected,axis=0)[[4,2]].round(4))
        alt = [metrics(r)[3] for r in rows if not metrics(r)[2]]
        print('nonfavorite count/mean',len(alt),np.mean(alt))
        windows = [(a,b) for a,b in zip(rows,rows[1:]) if a['game']==b['game'] and a['ply']+2==b['ply']]
        print('adjacent count/top both/joint mass',len(windows),
              np.mean([metrics(a)[2:4]*metrics(b)[2:4] for a,b in windows],axis=0))
    print('changed distributions',sum(not np.allclose(a['final'],b['final']) for a,b in pairs))


if __name__ == '__main__':
    report(*(list(map(json.loads,open(path))) for path in sys.argv[1:]))
