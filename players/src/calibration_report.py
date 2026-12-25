"""Reproduce the practice calibration checks from compact local fixtures.

Only reporting requires scikit-learn. The optional detector uses the same paired
features and grouped folds as the earlier six-position evaluation.
"""
from collections import defaultdict
import gzip
import json
from pathlib import Path
import random

import numpy as np
from bot import ROOT, TimeModel
from practice_rules import bullet_tail, decision_delay

from sklearn.pipeline import make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score

def summarize(rows,tag,bullet):
    decisions=[r[tag] for r in rows]
    times=np.round([r['seconds'] for r in decisions],1) if bullet else None
    losses=np.array([d['loss'] for d in decisions])
    features={k:np.mean([d[k] for d in decisions]) for k in ('check','attack','reverse','offer','capture','rec')}
    features.update(loss=losses.mean(),big=np.mean(losses>=10),perfect=np.mean(losses<.01))
    if bullet:
        features.update(median=np.median(times),instant=np.mean(times<=.3),long=np.mean(times>3),mean_time=np.mean(times))
    return list(features.values())

def classify(groups,tag,bullet):
    X=np.array([summarize(group,source,bullet) for group in groups for source in ('human',tag)])
    y=np.arange(len(X))%2
    p=np.zeros(len(X))
    for train,test in GroupKFold(5).split(X,y,np.arange(len(y))//2):
        model=make_pipeline(StandardScaler(),LogisticRegression(C=.1))
        model.fit(X[train],y[train])
        p[test]=model.predict_proba(X[test])[:,1]
    return round(np.mean((p>.5)==y).item(),4),round(roc_auc_score(y,p),4)

def book_distribution(q: np.ndarray, wp: np.ndarray, beta: float,
                      discount: float, margin: float) -> np.ndarray:
    """Return some weight to the repertoire without reviving cut-off moves.

    Discount the engine penalty only on the first few points of win probability.
    For larger gaps every additional point still carries the full penalty.
    """
    adjusted = q * np.exp(beta * discount * np.minimum(wp.max() - wp, margin))
    return adjusted / adjusted.sum()


def openings(rows: list[dict], name: str) -> None:
    """Multiclass Brier score over all legal choices, including unseen replies."""
    stats = []
    for row in rows:
        moves, prior, q, values = zip(*row['options'])
        q = np.asarray(q)
        beta, scale = (32, .75) if name == 'tal' else (20, .9)
        # Reconstruct the engine weight from the *full* policy entropy where available.
        if values[0] is not None:
            beta *= 1 - min(1., max(0., row['entropy'] - 1.)) * (1 - scale)
            new = book_distribution(q, np.asarray(values), beta, .65, .025)
        else:
            new = q
        actual = np.asarray(moves) == row['actual']
        stats.append([1 + p @ p - 2 * p @ actual for p in (q, new)])
    print('book decisions, Brier old/new', len(rows), np.mean(stats, axis=0).round(5))


def timing(rows: list[dict], cfg: dict, model: TimeModel, base: int) -> None:
    """Use identical latent pace draws and the same recorded clocks for both builds."""
    rng = random.Random(921)
    result = []
    for _ in range(30):
        game = None
        pace = None
        for r in rows:
            if game != r['game']:
                pace = None
                game = r['game']
            f, clock, phase = r['f'], r['clock'], r['phase']
            raw, pace = model.timed_turn(f, base, clock, rng, phase, pace)
            uncertainty = min(1., max(0., f[6] - 1.))
            old = raw
            if base == 60:
                if not f[7] and raw < 3.:
                    old = min(clock*.35, 3., raw*(1 + .07*(uncertainty + int(clock < 15))))
                if phase != 'opening':
                    old = bullet_tail(old, base, clock)
            new = decision_delay(raw, base, clock, phase, bool(f[10]), bool(f[7]),
                                 bool(r['forced']), uncertainty, cfg)
            result.append((r['real'], old, new))
    t = np.array(result).reshape(-1, len(rows), 3)
    print('timing human/old/new',len(rows),'positions')
    for key, mask in [('all', [True]*len(rows)),
                      ('opening', [r['phase']=='opening' for r in rows]),
                      ('pressure', [r['clock'] < base/4 for r in rows])]:
        a = t[:,mask,:]
        print(key, 'median', np.median(a,axis=1).mean(0).round(3),
              'mean', a.mean((0,1)).round(3), 'long %', (100*(a > base/20 + 1e-8).mean((0,1))).round(2))


def decisions(rows: list[dict], bullet: bool) -> None:
    """Compare frozen fixed-seed decisions, grouping six boards per game."""
    groups = defaultdict(list)
    for r in rows:
        groups[r['key']].append(r)
    print(len(groups), 'games, match %, loss pp, large errors %, attacks %, detector accuracy/AUC')
    for tag in ('human', 'old', 'cal'):
        stats = [[100*(r[tag]['uci']==r['actual']), r[tag]['loss'],
                  100*(r[tag]['loss']>=10), 100*r[tag]['attack']] for r in rows]
        print(tag, np.mean(stats,axis=0).round(4),
              classify(groups.values(),tag,bullet) if tag!='human' else '')


def main() -> None:
    for name in ('tal','caruana'):
        directory = Path(ROOT)/'bots'/name
        cfg = json.loads((directory/'config.json').read_text())
        model = TimeModel(json.loads((directory/'time.json').read_text()))
        items = defaultdict(list)
        with gzip.open(Path(ROOT)/'analysis'/'calibration'/(name+'.jsonl.gz'), 'rt') as stream:
            for r in map(json.loads, stream):
                items[r['kind']].append(r)
        print(name)
        openings(items['book'],name)
        timing(items['time'],cfg,model,600 if name=='tal' else 60)
        decisions(items['pair'],name=='caruana')


if __name__ == '__main__':
    main()
