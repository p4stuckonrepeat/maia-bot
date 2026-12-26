"""Measure the exported model on whole held-out games from cached features."""
from pathlib import Path
import argparse
import numpy as np
import onnxruntime as ort
from src.bullet_net import FEATURES
from train_bullet import split


def indicators(x):
    """Measure expected behavior without taking a single random sample."""
    # Version 2 layout in bullet_net.describe. The zero one-hot categories
    # for captured piece and promotion include ordinary non-captures.
    in_check = x[:, 4].astype(bool)
    no_capture = x[:, 28].astype(bool)
    no_promotion = x[:, 36].astype(bool)
    check = x[:, 99].astype(bool)
    quiet = no_capture & no_promotion & ~in_check & ~check
    exposed = x[:, 111] >= 1  # material scaled by three
    reversal = x[:, 117].astype(bool)
    return dict(capture=~no_capture, check=check, quiet_exposure=quiet & exposed,
                quiet_reversal=quiet & reversal)


def evaluate(folder, model, bucket=0, contexts=False):
    # Raw ONNX evaluation also accepts the v2 and v3 prefixes for a
    # paired comparison on identical positions without swapping live models.
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    net = ort.InferenceSession(str(model), options, providers=['CPUExecutionProvider'])
    width = net.get_inputs()[0].shape[-1]
    if width not in (159, 207, FEATURES):
        raise ValueError('Expected a v2, v3 or v4 Bullet model')
    groups = {}
    totals = {}
    count = hits = 0
    loss = sampled = random = 0.
    for path in sorted(folder.glob('*.npz')):
        with np.load(path) as data:
            games, n, y = data['game'], data['n'], data['y']
            test = np.array([split(g) == bucket for g in games])
            if not test.any():
                continue
            x = data['x'][np.repeat(test, n)].astype(np.float32)
        if x.shape[1] < width or (contexts and x.shape[1] != FEATURES):
            raise ValueError('Rebuild stale feature shards with prepare_bullet.py')
        logits = net.run(None, {'features': x[:, :width]})[0][:, 0].astype(np.float64)
        flags = indicators(x)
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
            if contexts:
                rows = x[offset:offset+size]
                for label, active in (
                    ('Under 9 seconds', rows[0, 0] < .15),
                    ('Recapture available', rows[:, 160].any()),
                    ('Last mover attacks a movable piece', rows[:, 162].any()),
                    ('New defense available', rows[:, 172].any()),
                    ('Movable piece newly attacked', rows[:, 239].any()),
                    ('Can replace lost support', rows[:, 248].any()),
                ):
                    if active:
                        groups.setdefault(label, []).append((p.argmax() == actual, p[actual]))
            for name, flag in flags.items():
                pair = totals.setdefault(name, [0, 0.])
                pair[0] += int(flag[offset + actual])
                pair[1] += p @ flag[offset:offset+size]
            offset += size
    for label, values in groups.items():
        top, expected = np.mean(values, axis=0)
        print(f'{label} ({len(values)}), top match {top:.3%}, expected sampled match {expected:.3%}')
    for name, (real, predicted) in totals.items():
        print(f'{name} recorded {real/count:.3%}, expected {predicted/count:.3%}')
    print(f'{count} choices, top match {hits/count:.3%}, expected sampled match {sampled/count:.3%}, '
          f'uniform match {random/count:.3%}, log loss {loss/count:.5f}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('model', type=Path)
    parser.add_argument('--validation', action='store_true')
    parser.add_argument('--contexts', action='store_true', help='Report overlapping decision groups')
    args = parser.parse_args()
    evaluate(args.folder, args.model, int(args.validation), args.contexts)
