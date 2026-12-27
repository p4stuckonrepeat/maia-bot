"""Fit regularized policy residuals on recorded Toby outputs. CPU, NumPy/SciPy."""
import argparse
import json
from pathlib import Path

import chess
import numpy as np
from scipy.optimize import minimize

from profiles.toby_style import features, forward, LIMIT, VERSION


class Dataset:
    def __init__(self, rows):
        xs, logp, y, sizes, gids = [], [], [], [], []
        for row in rows:
            board = chess.Board()
            for uci in row['moves']:
                board.push(chess.Move.from_uci(uci))
            moves = [chess.Move.from_uci(u) for u in row['policy']]
            p = list(row['policy'].values())
            xs.append(features(board, moves, p, row['clock']))
            logp.extend(np.log(np.maximum(p, 1e-30)) / (1.2 if row['name'] == 'hikaru' else 1.))
            y.append(list(row['policy']).index(row['played']))
            sizes.append(len(moves))
            gids.append(row['gid'])
        self.x = np.concatenate(xs)
        self.logp = np.array(logp)
        self.offset = np.cumsum([0]+sizes[:-1])
        self.group = np.repeat(np.arange(len(y)), sizes)
        self.played = self.offset + y
        self.gids = np.asarray(gids)

    def probs(self, delta):
        logits = self.logp + delta
        exp = np.exp(logits)
        return exp / np.add.reduceat(exp, self.offset)[self.group]

    def metrics(self, head=None):
        p = self.probs(0 if head is None else forward(self.x, head)[0])
        actual = p[self.played]
        return np.stack([-np.log(actual), 1-2*actual+np.add.reduceat(p*p, self.offset),
                         actual == np.maximum.reduceat(p, self.offset), actual], axis=1)


def fit(data, penalty, preference, width=5):
    x = data.x
    d = x.shape[1]
    shapes = dict(skip=(d,), w=(d, width), b=(width,), out=(width,))
    size = sum(np.prod(s) for s in shapes.values())
    def unpack(flat):
        out = {}
        for k, s in shapes.items():
            n = np.prod(s)
            out[k] = flat[:n].reshape(s)
            flat = flat[n:]
        return out

    # Regularize around the historical move preferences and a small initial projection.
    prior = np.zeros(size)
    unpack(prior)['skip'][:] = preference
    rng = np.random.default_rng(413)
    unpack(prior)['w'][:] = rng.normal(0., .3, (d, width))
    reg = np.full(size, float(penalty))
    unpack(reg)['skip'][:6] *= .18
    unpack(reg)['w'][:] *= .5
    def objective(flat):
        head = unpack(flat)
        delta, hidden = forward(x, head)
        diff = flat-prior
        p = data.probs(delta)
        loss = -np.log(p[data.played]).sum() + .5 * np.dot(reg*diff, diff)
        p[data.played] -= 1
        g = p * (1 - (delta/LIMIT)**2)
        dh = g[:, None] * head['out'] * (1-hidden**2)
        grad = np.concatenate([x.T @ g, (x.T @ dh).ravel(), dh.sum(0), hidden.T @ g])
        return loss, grad + reg*diff
    result = minimize(objective, prior, jac=True, method='L-BFGS-B', options={'maxiter': 90})
    if not result.success:
        raise RuntimeError(result.message)
    return unpack(result.x)


def report(tag, data, head, test=False):
    base = data.metrics()
    new = data.metrics(head)
    print(tag, len(base), len(set(data.gids)), 'games', 'base', base.mean(0), 'style', new.mean(0))
    if test:
        rng = np.random.default_rng(433)
        groups, idx = np.unique(data.gids, return_inverse=True)
        counts = np.bincount(idx)
        totals = np.array([np.bincount(idx, weights=d) for d in (new-base).T]).T
        ix = rng.integers(len(groups), size=(2000, len(groups)))
        boot = totals[ix].sum(1)/counts[ix].sum(1)[:,None]
        print('95% game bootstrap delta', np.quantile(boot, [.025,.975], axis=0))


def main(args):
    rows = [json.loads(line) for line in Path(args.samples).read_text().splitlines()]
    priors = json.loads(Path(args.priors).read_text())
    excluded = set(priors['tal']['excluded'])
    rows = [r for r in rows if r['gid'] not in excluded]
    np.set_printoptions(precision=5)
    heads = {}
    for name in ('tal', 'hikaru'):
        part = [r for r in rows if r['name']==name]
        train = Dataset([r for r in part if r['split'] < 6])
        dev = Dataset([r for r in part if 6 <= r['split'] < 8])
        print(name, 'train', len(train.played), 'games', len(set(train.gids)))
        trials = []
        for penalty in (50, 150, 450):
            for strength in (0., .5, 1.):
                head = fit(train, penalty, np.asarray(priors[name]['6'])*strength)
                report((penalty, strength), dev, head)
                trials.append((dev.metrics(head)[:,0].mean(), penalty, strength))
        _, penalty, strength = min(trials)
        print('selected', penalty, strength, flush=True)
        if args.output:
            full = Dataset([r for r in part if r['split'] < 8])
            print('refit', len(full.played), 'games', len(set(full.gids)))
            heads[name] = fit(full, penalty, np.asarray(priors[name]['8'])*strength)
            # The first Tal evaluation overfit. Freeze a conservative output
            # scale before the additional, disjoint Tal confirmation replay.
            if name == 'tal':
                for key in ('skip', 'out'):
                    heads[name][key] *= .35
    if args.output:
        Path(args.output).write_text(json.dumps(dict(version=VERSION, heads=heads),
            default=lambda a:a.tolist(), separators=(',', ':'))+'\n')
        for name, head in heads.items():
            test = Dataset([r for r in rows if r['name']==name and r['split'] >= 8])
            report(name, test, head, True)
            report('opposite head', test, heads['tal' if name=='hikaru' else 'hikaru'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('samples')
    parser.add_argument('priors')
    parser.add_argument('--output')
    main(parser.parse_args())
