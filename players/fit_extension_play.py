"""Reproduce the v43 move preferences using the existing v41 frozen predictions.

Run python -m players.fit_extension_play priors.json turns.jsonl confirm.jsonl
after preparing the data as described in players/ALTER-EGO.md. The optional
confirmation file only contributes to the comparison. Never fit the ending rules.
"""
import argparse
import json
from pathlib import Path

import chess
import numpy as np
from scipy.optimize import minimize

from profiles import extension_play as play
from profiles import toby_style
from profiles.players import repertoire


def turns(sources, prior):
    heads = toby_style.load_heads()
    excluded = set(json.loads(Path(prior).read_text())['tal']['excluded'])
    profiles = json.loads((Path(__file__).resolve().parents[1]/'profiles/alter_egos.json').read_text())
    for source in sources:
        with open(source) as stream:
            for line in stream:
                row = json.loads(line)
                name = row['name']
                if row['gid'] in excluded:
                    continue
                board = chess.Board()
                for uci in row['moves']:
                    board.push(chess.Move.from_uci(uci))
                if repertoire(profiles[name], board):
                    continue
                moves = [chess.Move.from_uci(u) for u in row['policy']]
                raw = list(row['policy'].values())
                weights = toby_style.weights(board, moves, raw, row['clock'],
                                             'bullet' if name == 'hikaru' else 'rapid', heads[name])
                yield row, board, moves, weights


def fit(rows, penalty=80.):
    x = np.concatenate([r[0] for r in rows]).astype(float)
    w = np.concatenate([r[1] for r in rows])
    sizes = [len(r[1]) for r in rows]
    offset = np.cumsum([0]+sizes[:-1])
    played = offset + [r[2] for r in rows]
    index = np.repeat(np.arange(len(rows)), sizes)

    def objective(coef):
        weights = w * np.exp(x @ coef)
        p = weights / np.add.reduceat(weights, offset)[index]
        loss = -np.log(p[played]).sum() + .5 * penalty * (coef @ coef)
        p[played] -= 1
        return loss, x.T @ p + penalty * coef

    result = minimize(objective, np.zeros(x.shape[1]), jac=True, method='L-BFGS-B')
    if not result.success:
        raise RuntimeError(result.message)
    return result.x.round(5).tolist()


def scores(weights, index):
    p = np.asarray(weights) / sum(weights)
    return -np.log(p[index]), 1 - 2*p[index] + p@p, p[index] == p.max(), p[index]


def report(sources, prior):
    training = {name: [] for name in play.FEATURES}
    audit = {name: [] for name in play.FEATURES}
    for row, board, moves, weights in turns(sources, prior):
        name = row['name']
        index = list(row['policy']).index(row['played'])
        if row['split'] < 8:
            training[name].append((play.features(name, board, moves), weights, index))
        else:
            updated = play.adjust(name, board, moves, weights, row['clock'])
            audit[name].append((scores(weights, index), scores(updated, index)))
    for name in training:
        print(name, len(training[name]), 'training turns')
        print(dict(zip(play.FEATURES[name], fit(training[name]))))
        print(len(audit[name]), 'comparison turns. v42 then', play.VERSION, 'log loss/Brier/top/sampled')
        print(np.mean(audit[name], axis=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prior')
    parser.add_argument('sources', nargs='+')
    args = parser.parse_args()
    report(args.sources, args.prior)
