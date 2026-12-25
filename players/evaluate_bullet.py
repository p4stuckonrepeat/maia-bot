"""Measure the exported model on whole held-out games from cached features."""
from pathlib import Path
import sys
import numpy as np
from src.bullet_net import BulletNet
from train_bullet import split


def evaluate(folder, model):
    net = BulletNet(model)
    count = hits = 0
    loss = sampled = random = 0.
    for path in sorted(folder.glob('*.npz')):
        with np.load(path) as data:
            games, n, y = data['game'], data['n'], data['y']
            test = np.array([split(g) == 0 for g in games])
            if not test.any():
                continue
            x = data['x'][np.repeat(test, n)].astype(np.float32)
        logits = net.net.run(None, {'features': x})[0][:, 0].astype(np.float64)
        offset = 0
        for size, actual in zip(n[test], y[test]):
            scores = logits[offset:offset+size]
            p = np.exp(scores - scores.max())
            p /= p.sum()
            count += 1
            hits += int(p.argmax() == actual)
            sampled += p[actual]
            loss -= np.log(p[actual])
            random += 1 / size
            offset += size
    print(f'{count} choices, top match {hits/count:.3%}, expected sampled match {sampled/count:.3%}, '
          f'uniform match {random/count:.3%}, log loss {loss/count:.5f}')


if __name__ == '__main__':
    evaluate(*map(Path, sys.argv[1:]))
