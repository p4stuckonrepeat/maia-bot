"""Bounded, resumable v11 experiments with frozen fixtures and native controls."""
import argparse
from collections import OrderedDict
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import time

import chess
import chess.pgn
import numpy as np

from research.v10.fit_style import archive
from research.v10.behavior_benchmark import winner
from tal.protocol import game_id
from tal.v10_policy import TalSearch
from tal.v10_style import HistoricalStyle, phase
from tal.v11_policy import TalSearch11


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(r):
    b = chess.Board()
    for u in r['history']:
        b.push_uci(u)
    if b.fen() != r['fen']:
        raise ValueError('fixture history mismatch')
    return b


def freeze(archive_path, destination, per_role=60):
    if destination.exists():
        manifest = json.loads(destination.read_text())
        if manifest['archive_sha256'] != sha(archive_path):
            raise ValueError('archive changed after fixture freeze')
        return manifest
    (train, validation, test), skipped, digest = archive(archive_path)
    previous = json.loads(Path('research/v10/behavior-v1/manifest.json').read_text())
    used = {r['game'] for r in previous['fixtures']}
    fitted_prefixes = {tuple(g['moves'][:24]) for g in train}
    selected, selected_ids, selected_prefixes = [], set(), set()
    for role, games in (('development', validation), ('qualification', test)):
        for side in chess.COLORS:
            count = 0
            for g in sorted(games, key=lambda g: hashlib.sha256(('tal11-fixture-v1:'+game_id(g)).encode()).hexdigest()):
                gid = game_id(g)
                prefix = tuple(g['moves'][:24])
                if (g['tal'] != side or gid in used or gid in selected_ids
                        or prefix in fitted_prefixes or prefix in selected_prefixes):
                    continue
                board, own = chess.Board(), []
                for ply, u in enumerate(g['moves']):
                    if ply >= 30 and board.turn == side and not board.is_game_over(claim_draw=True):
                        own.append({'role': role, 'game': gid, 'year': g['year'], 'result': g['result'],
                                    'side': side, 'ply': ply, 'fen': board.fen(), 'actual': u,
                                    'phase': phase(board), 'history': [m.uci() for m in board.move_stack]})
                    board.push_uci(u)
                if len(own) < 6:
                    continue
                start = int(hashlib.sha256(('segment:'+gid).encode()).hexdigest()[:8], 16) % (len(own)-5)
                selected.extend(own[start:start+6])
                selected_ids.add(gid)
                selected_prefixes.add(prefix)
                count += 6
                if count >= per_role//2:
                    break
            if count != per_role//2:
                raise ValueError('insufficient disjoint games for requested sample')
    manifest = {'protocol': 'tal11-fixtures-v1', 'archive_sha256': digest, 'skipped': skipped,
                'selection': 'hash order, 5 games/color/role, contiguous 6 own decisions after ply30',
                'exclusions': 'all train first24-ply prefixes; prior v10 behavior games; cross-role prefixes and games',
                'exposure': 'new to v10 behavior benchmark; earlier research/pretraining exposure not ruled out',
                'fixtures': selected}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(manifest, separators=(',', ':'))+'\n')
    return manifest


class MemoNet:
    """Share identical predictions across ablations, without changing board budgets.

    Wallclock budgets are disabled for reproducible paired research only. These
    cached timings are not advertised as production latency.
    """
    def __init__(self, base):
        self.base = base
        self.cache = OrderedDict()
        self.requests = self.evaluations = 0

    def predict_batch(self, items):
        keys = [(i.time_control or 'classical', i.board.root().fen(),
                 tuple(m.uci() for m in i.board.move_stack)) for i in items]
        missing = list(dict.fromkeys(k for k in keys if k not in self.cache))
        bykey = dict(zip(keys, items))
        if missing:
            predictions = self.base.predict_batch([bykey[k] for k in missing])
            for k, p in zip(missing, predictions, strict=True):
                self.cache[k] = p
            self.evaluations += len(missing)
        self.requests += len(items)
        result = [self.cache[k] for k in keys]
        while len(self.cache) > 8192:
            self.cache.popitem(last=False)
        return result


def metrics(rows, name):
    rr = [r for r in rows if name in r['policies']]
    groups = sorted({r['game'] for r in rr})
    if not groups:
        return {}
    sequence = {}
    for k in (3, 5):
        values = []
        for g in groups:
            gr = sorted((r for r in rr if r['game'] == g), key=lambda r: r['ply'])
            for start in range(len(gr)-k+1):
                segment = gr[start:start+k]
                if all(r['ply'] == segment[0]['ply']+2*i for i, r in enumerate(segment)):
                    values.append(all(r['policies'][name]['move'] == r['actual'] for r in segment))
        sequence[str(k)] = {'windows': len(values), 'exact': sum(values),
                            'rate': sum(values)/len(values) if values else None}
    return {'positions': len(rr), 'games': len(groups),
            'exact': sum(r['policies'][name]['move'] == r['actual'] for r in rr),
            'nll': sum(r['policies'][name]['nll'] for r in rr)/len(rr),
            'sequences': sequence,
            'by_phase': {ph: {'positions': len(sub), 'exact': sum(r['policies'][name]['move'] == r['actual'] for r in sub),
                              'nll': sum(r['policies'][name]['nll'] for r in sub)/len(sub)}
                         for ph in sorted({r['phase'] for r in rr}) if (sub := [r for r in rr if r['phase'] == ph])}}


def paired(rows, candidate, baseline='v10'):
    rows = [r for r in rows if candidate in r['policies'] and baseline in r['policies']]
    games = sorted({r['game'] for r in rows})
    a = np.array([[sum((r['policies'][candidate]['move'] == r['actual'])-(r['policies'][baseline]['move'] == r['actual'])
                       for r in rows if r['game'] == g),
                   sum(r['policies'][candidate]['nll']-r['policies'][baseline]['nll'] for r in rows if r['game'] == g),
                   sum(r['game'] == g for r in rows)] for g in games], dtype=float)
    rng = np.random.default_rng(110011)
    samples = a[rng.integers(len(a), size=(3000, len(a)))].sum(1)
    total = a.sum(0)
    return {'top1_delta': total[0]/total[2], 'top1_delta_game_bootstrap95': np.quantile(samples[:, 0]/samples[:, 2], [.025, .975]).tolist(),
            'nll_delta': total[1]/total[2], 'nll_delta_game_bootstrap95': np.quantile(samples[:, 1]/samples[:, 2], [.025, .975]).tolist()}


def historical(args, manifest, ref):
    rows = [r for r in manifest['fixtures'] if r['role'] == args.stage]
    destination = args.output/(args.stage+'.jsonl')
    completed = [json.loads(line) for line in destination.read_text().splitlines()] if destination.exists() else []
    if [r['game']+':'+str(r['ply']) for r in completed] != [r['game']+':'+str(r['ply']) for r in rows[:len(completed)]]:
        raise ValueError('resume order differs from frozen fixtures')
    models = {'v10': TalSearch(ref, HistoricalStyle(), 'rapid'),
              'v11': TalSearch11(ref, mode='rapid'),
              'v11_classical_input': TalSearch11(ref, mode='rapid', condition_mode=False)}
    # Equal computational board ceilings isolate continuation changes. Runtime
    # evaluation uses the genuine wallclock profiles in separate arena runs.
    for p in models.values():
        p.profile = replace(p.profile, soft_seconds=1e9)
    started = time.monotonic()
    with destination.open('a') as f:
        for i, r in enumerate(rows[len(completed):], len(completed)):
            b = replay(r)
            result = {}
            for name, model in models.items():
                q = model.weights(b)
                result[name] = {'move': winner(q), 'nll': -math.log(max(q[r['actual']], 1e-12)),
                                'probabilities': q, 'stats': model.last_stats}
            record = {**r, 'policies': result}
            completed.append(record)
            f.write(json.dumps(record, separators=(',', ':'))+'\n')
            f.flush()
            if (i+1) % 6 == 0:
                print(json.dumps({'stage': args.stage, 'done': i+1, 'total': len(rows),
                                  'elapsed_s': round(time.monotonic()-started),
                                  'exact': {n: metrics(completed, n)['exact'] for n in models}}), flush=True)
    report = {'protocol': 'tal11-paired-v1', 'stage': args.stage,
              'fixture_manifest_sha256': sha(args.output/'manifest.json'),
              'policy_sha256': sha(Path('tal/v11_policy.py')),
              'budget': '93 boards each; no wallclock cutoff; predictions memoized across controls',
              'metrics': {n: metrics(completed, n) for n in models},
              'paired': {n: paired(completed, n) for n in models if n != 'v10'},
              'limits': ['Historical time controls are unlabelled; mode-conditioned replay is not authentic Tal-per-mode evidence.',
                         'Frozen weights: search reasoning experiment, not evidence of improved learned neural representations.',
                         'Small game-level sample; upstream and earlier-research overlap unknown.',
                         'No platform detector access, calibrated Elo or production latency estimate.']}
    (args.output/(args.stage+'-report.json')).write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2), flush=True)


def roots(args, manifest, ref):
    from chessds_dsc.predictor import PositionInput
    rows = [r for r in manifest['fixtures'] if r['role'] == 'development']
    records = []
    for i, r in enumerate(rows):
        b = replay(r)
        pp = ref.net.predict_batch([PositionInput(b, time_control=m) for m in ('bullet', 'blitz', 'rapid', 'classical')])
        policies = {mode: {'move': winner(p.moves), 'nll': -math.log(max(p.moves[r['actual']], 1e-12)),
                           'inputs': {'time_control': p.inputs.time_control, 'elo_mover': p.inputs.elo_mover,
                                      'elo_opponent': p.inputs.elo_opponent, 'history_boards': p.inputs.history_boards}}
                    for mode, p in zip(('bullet', 'blitz', 'rapid', 'classical'), pp, strict=True)}
        records.append({**r, 'policies': policies})
        if (i+1) % 12 == 0:
            print(json.dumps({'stage': 'roots', 'done': i+1, 'total': len(rows)}), flush=True)
    (args.output/'root-modes.jsonl').write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in records))
    report = {'metrics': {m: metrics(records, m) for m in ('bullet', 'blitz', 'rapid', 'classical')},
              'warning': 'Unlabelled historical games cannot qualify Tal blitz/bullet accuracy or historical thinking times.'}
    (args.output/'root-modes-report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--stage', choices=('freeze', 'roots', 'development', 'qualification'), required=True)
    args = p.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = freeze(args.archive, args.output/'manifest.json')
    if args.stage == 'freeze':
        print(json.dumps({'frozen': len(manifest['fixtures']), 'sha256': sha(args.output/'manifest.json')}))
        return
    from research.v6_independent.foundation_loader import load
    from types import SimpleNamespace
    foundation = load(args.checkpoint, 'dsc-150m', threads=2)
    ref = SimpleNamespace(net=MemoNet(foundation.net))
    (roots if args.stage == 'roots' else historical)(args, manifest, ref)


if __name__ == '__main__':
    main()
