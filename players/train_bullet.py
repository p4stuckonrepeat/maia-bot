"""Fit a legal-move classifier from random weights on game-disjoint splits."""
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np
import torch
from torch import nn
from src.bullet_net import FEATURES


def split(game):
    bucket = int(sha256(game.encode()).hexdigest(), 16) % 10
    return min(bucket, 2)  # 0 test, 1 validation, 2 train


def dataset(folder):
    parts = [[], [], []]
    names = [set(), set(), set()]
    for path in sorted(folder.glob('*.npz')):
        with np.load(path) as data:
            x, y, lengths, games = (data[k] for k in ('x', 'y', 'n', 'game'))
        if x.shape[-1] != FEATURES:
            raise ValueError(f'Run prepare_bullet.py again to rebuild stale features in {path}')
        offset = 0
        for n, label, game in zip(lengths, y, games):
            k = split(game)
            names[k].add(game)
            parts[k].append((torch.from_numpy(x[offset:offset+n]), label))
            offset += n
    for ids, rows in zip(names, parts):
        print(len(ids), 'games', len(rows), 'positions', flush=True)
    return parts


def batches(rows):
    # Bucket similar move counts together to minimize padding.
    rows.sort(key=lambda r: len(r[0]))
    result = []
    for i in range(0, len(rows), 256):
        x, y = zip(*rows[i:i+256])
        sizes = torch.tensor([len(v) for v in x])
        mask = torch.arange(max(sizes).item())[None, :] >= sizes[:, None]
        result.append((nn.utils.rnn.pad_sequence(x, batch_first=True), mask, torch.tensor(y)))
    return result


def epoch(model, data, optimizer=None):
    total = hit = count = 0
    model.train(optimizer is not None)
    with torch.set_grad_enabled(optimizer is not None):
        for i in torch.randperm(len(data)):
            x, mask, target = data[i]
            scores = model(x.float()).squeeze(-1).masked_fill(mask, -torch.inf)
            loss = nn.functional.cross_entropy(scores, target)
            if optimizer:
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
            total += loss.item() * len(target)
            hit += (scores.argmax(1) == target).sum().item()
            count += len(target)
    return total / count, hit / count


def train(folder, output):
    torch.manual_seed(71)
    torch.set_num_threads(2)
    test, valid, training = map(batches, dataset(folder))
    model = nn.Sequential(nn.Linear(training[0][0].shape[-1], 96), nn.ReLU(),
                          nn.Dropout(.12), nn.Linear(96, 48), nn.ReLU(),
                          nn.Linear(48, 1, bias=False))
    optimizer = torch.optim.AdamW(model.parameters(), lr=.003)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=24, eta_min=.0003)
    best = float('inf')
    for step in range(24):
        loss, hit = epoch(model, training, optimizer)
        score, match = epoch(model, valid)
        schedule.step()
        print(step, loss, hit, score, match, flush=True)
        if score < best:
            best, last = score, step
            weights = {k: v.detach().numpy().copy() for k, v in model.named_parameters()}
        elif step - last >= 4:
            break
    model.load_state_dict({k: torch.from_numpy(v) for k, v in weights.items()})
    print('test loss and match', epoch(model, test))
    export(model, output)


def export(model, output):
    model.eval()
    torch.onnx.export(model, torch.zeros(4, model[0].in_features), output,
                      input_names=['features'], output_names=['logits'],
                      dynamic_axes={'features': {0: 'moves'}, 'logits': {0: 'moves'}},
                      opset_version=17, dynamo=False)


if __name__ == '__main__':
    train(*map(Path, sys.argv[1:]))
