"""Bounded Tal sequence adaptation; human labels only, no engine decisions.

This changes actual transformer weights via low-rank adapters, not a feature
bonus. Selection is on development data; exports remain unqualified research.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import time

import chess
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from research.v10.fit_style import archive
from research.v11.benchmark import metrics, paired, replay, winner
from tal.protocol import game_id
from tal.v10_style import phase
from tal.v11_adapter import install


def objective(logits, wdl, teacher_logits, teacher_wdl, target, legal):
    ce = F.cross_entropy(logits, target, reduction='none')
    if len(ce) % 3:
        raise ValueError('training batch must contain intact three-own-decision sequences')
    # Mask before multiplication: 0 * -inf is NaN, even on illegal moves.
    student_log = torch.where(legal, F.log_softmax(logits, -1), 0.)
    teacher_log = torch.where(legal, F.log_softmax(teacher_logits, -1), 0.)
    teacher_p = F.softmax(teacher_logits, -1)
    policy_kl = (teacher_p*(teacher_log-student_log)).sum(-1).mean()
    wdl_kl = F.kl_div(F.log_softmax(wdl, -1), F.softmax(teacher_wdl, -1), reduction='batchmean')
    return ce.mean()+.2*ce.reshape(-1, 3).max(-1).values.mean()+.2*policy_kl+.5*wdl_kl


def sequences(games, cap, forbidden_prefixes=()):
    rows = []
    for g in sorted(games, key=lambda g: hashlib.sha256(('tal11-neural-v1:'+game_id(g)).encode()).hexdigest()):
        if tuple(g['moves'][:24]) in forbidden_prefixes:
            continue
        b, eligible = chess.Board(), []
        for ply, u in enumerate(g['moves']):
            if ply >= 24 and b.turn == g['tal'] and not b.is_game_over(claim_draw=True):
                eligible.append({'game': game_id(g), 'ply': ply, 'fen': b.fen(), 'actual': u,
                                 'history': [m.uci() for m in b.move_stack], 'phase': phase(b),
                                 'result': g['result']})
            b.push_uci(u)
        if len(eligible) < 9:
            continue
        start = int(hashlib.sha256(('window:'+game_id(g)).encode()).hexdigest()[:8], 16) % (len(eligible)-8)
        selected = eligible[start:start+9]
        if any(r['ply'] != selected[0]['ply']+2*i for i, r in enumerate(selected)):
            continue
        rows.extend(selected)
        if len(rows) >= cap:
            break
    return rows[:cap//3*3]


def encode(net, rows):
    from chessds_dsc.predictor import PositionInput
    encoded, targets = [], []
    for r in rows:
        e = net._encode(PositionInput(replay(r), time_control='classical'))
        targets.append(dict(e['legal_pairs'])[r['actual']])
        encoded.append(e)
    return {'tokens': torch.from_numpy(np.stack([e['tokens'] for e in encoded])),
            'legal': torch.from_numpy(np.stack([e['legal'] for e in encoded])).bool(),
            **{k: torch.tensor([e[k] for e in encoded], dtype=torch.float32 if k.startswith('elo_') else torch.long)
               for k in ('elo_mover', 'elo_opp', 'tc', 'rsys', 'venue', 'hist_count')},
            'target': torch.tensor(targets, dtype=torch.long)}


def batch(data, ids):
    return {k: v[ids] for k, v in data.items() if k != 'target'}, data['target'][ids]


@torch.no_grad()
def evaluate(net, rows, batch_size=12):
    from chessds_dsc.predictor import PositionInput
    out = []
    for i in range(0, len(rows), batch_size):
        rr = rows[i:i+batch_size]
        pp = net.predict_batch([PositionInput(replay(r), time_control='classical') for r in rr])
        for r, pred in zip(rr, pp, strict=True):
            out.append({**r, 'policies': {'candidate': {'move': winner(pred.moves),
                         'nll': -np.log(max(pred.moves[r['actual']], 1e-12))}}})
    return out


def eligible(candidate, baseline):
    if candidate['nll'] > baseline['nll']-.005 or candidate['exact'] < baseline['exact']:
        return False
    if any(candidate['sequences'][k]['exact'] < baseline['sequences'][k]['exact'] for k in ('3', '5')):
        return False
    return all(candidate['by_phase'][p]['exact']/v['positions'] >= v['exact']/v['positions']-.02
               for p, v in baseline['by_phase'].items())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--train-positions', type=int, default=12000)
    p.add_argument('--validation-positions', type=int, default=300)
    p.add_argument('--epochs', type=int, default=2)
    p.add_argument('--max-seconds', type=int, default=7200)
    args = p.parse_args()
    if not (9 <= args.train_positions <= 18000 and 99 <= args.validation_positions <= 600
            and 1 <= args.epochs <= 2 and 60 <= args.max_seconds <= 7200):
        p.error('research exceeds declared bounded budget')
    args.output.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(110012)
    (train, validation, _test), skipped, digest = archive(args.archive)
    fitted = sequences(train, args.train_positions)
    valid = sequences(validation, args.validation_positions, {tuple(g['moves'][:24]) for g in train})
    if len(valid) < 99:
        raise ValueError('insufficient disjoint validation data')
    if {r['game'] for r in fitted} & {r['game'] for r in valid}:
        raise ValueError('game leakage')
    # Exact position exclusion is additional to game/opening separation.
    fitted_fens = {' '.join(r['fen'].split()[:4]) for r in fitted}
    clean = []
    for i in range(0, len(valid), 3):
        triple = valid[i:i+3]
        if not any(' '.join(r['fen'].split()[:4]) in fitted_fens for r in triple):
            clean.extend(triple)
    valid = clean
    if len(valid) < 99:
        raise ValueError('insufficient validation after exact-position exclusion')
    from research.v6_independent.foundation_loader import load
    ref = load(args.checkpoint, 'dsc-150m', threads=2)
    base_rows = evaluate(ref.net, valid)
    baseline = metrics(base_rows, 'candidate')
    data = encode(ref.net, fitted)
    modules = install(ref.net.model)
    params = {n: v for n, v in ref.net.model.named_parameters() if v.requires_grad}
    optimizer = torch.optim.AdamW(params.values(), lr=1e-4, weight_decay=.02)
    generator = torch.Generator().manual_seed(110013)
    report = {'protocol': 'tal11-neural-sequence-v1', 'archive_sha256': digest, 'skipped': skipped,
              'train_positions': len(fitted), 'train_games': len({r['game'] for r in fitted}),
              'validation_positions': len(valid), 'validation_games': len({r['game'] for r in valid}),
              'train_results': dict(Counter(r['result'] for r in fitted)),
              'trainable_parameters': sum(v.numel() for v in params.values()),
              'baseline': baseline, 'snapshots': [], 'selected_step': 0, 'promoted': False,
              'limits': ['Development validation only; original test is never loaded for evaluation or tuning.',
                         'Unknown historical time controls; training context is explicitly classical.',
                         'Unknown upstream pretraining overlap. A trained adapter is not yet a qualified opponent.',
                         'Selection needs independent qualification, tactical negatives and autonomous games.',
                         'No engine labels, detector score, invented mistakes or timing imitation.']}
    manifest = {'archive_sha256': digest, 'train': [{k: r[k] for k in ('game', 'ply', 'actual')} for r in fitted],
                'validation': [{k: r[k] for k in ('game', 'ply', 'actual')} for r in valid]}
    (args.output/'manifest.json').write_text(json.dumps(manifest, separators=(',', ':'))+'\n')
    def save():
        (args.output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    save()
    started, step, best_nll = time.monotonic(), 0, baseline['nll']
    stop = False
    for epoch in range(args.epochs):
        for ids in torch.randperm(len(fitted)//3, generator=generator).split(4):
            indices = (ids[:, None]*3+torch.arange(3)[None, :]).flatten()
            kw, target = batch(data, indices)
            for m in modules:
                m.enabled = False
            with torch.no_grad():
                teacher_logits, teacher_wdl = ref.net.model(**kw)
            for m in modules:
                m.enabled = True
            logits, wdl = ref.net.model(**kw)
            loss = objective(logits, wdl, teacher_logits, teacher_wdl, target, kw['legal'])
            if not torch.isfinite(loss):
                raise ValueError('nonfinite adaptation loss')
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(params.values(), 1.)
            optimizer.step()
            step += 1
            stop = time.monotonic()-started >= args.max_seconds
            if step % 100 == 0:
                print(json.dumps({'step': step, 'epoch': epoch+1, 'loss': float(loss.detach()),
                                  'elapsed_s': round(time.monotonic()-started)}), flush=True)
            if step % 300 == 0 or stop:
                rows = evaluate(ref.net, valid)
                score = metrics(rows, 'candidate')
                for r, base in zip(rows, base_rows, strict=True):
                    r['policies']['baseline'] = base['policies']['candidate']
                snapshot = {'step': step, 'epoch': epoch+1, 'metrics': score,
                            'paired': paired(rows, 'candidate', 'baseline'), 'eligible': eligible(score, baseline)}
                report['snapshots'].append(snapshot)
                if snapshot['eligible'] and score['nll'] < best_nll:
                    best_nll = score['nll']
                    report['selected_step'] = step
                    torch.save({'protocol': report['protocol'], 'rank': 4, 'depth': 2,
                                'parameters': {n: v.detach().clone() for n, v in params.items()},
                                'archive_sha256': digest}, args.output/'candidate.pt')
                report['elapsed_s'] = round(time.monotonic()-started)
                save()
                print(json.dumps(snapshot), flush=True)
            if stop:
                break
        if stop:
            break
    # An epoch boundary may not coincide with a snapshot. Evaluate the final
    # trained state and keep it only under the same predeclared gate.
    rows = evaluate(ref.net, valid)
    score = metrics(rows, 'candidate')
    for r, base in zip(rows, base_rows, strict=True):
        r['policies']['baseline'] = base['policies']['candidate']
    final = {'step': step, 'metrics': score, 'eligible': eligible(score, baseline),
             'paired': paired(rows, 'candidate', 'baseline')}
    report['final'] = final
    if final['eligible'] and score['nll'] < best_nll:
        report['selected_step'] = step
        torch.save({'protocol': report['protocol'], 'rank': 4, 'depth': 2,
                    'parameters': {n: v.detach().clone() for n, v in params.items()},
                    'archive_sha256': digest}, args.output/'candidate.pt')
    report.update(completed_steps=step, budget_stop=stop, elapsed_s=round(time.monotonic()-started))
    save()
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
