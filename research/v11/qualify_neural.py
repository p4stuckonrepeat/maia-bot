"""Freeze a new game-level qualification before seeing the trained adapter.

No training or model selection uses these labels. A passing root-policy result
still requires tactical negatives and autonomous strength checks before release.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import chess

from research.v10.fit_style import archive
from research.v11.benchmark import metrics, paired, replay, winner
from research.v11.train_neural import eligible, sequences
from tal.protocol import game_id
from tal.v10_style import phase


def fingerprint(rows):
    return hashlib.sha256(json.dumps([{k: r[k] for k in ('game', 'ply', 'actual')} for r in rows],
                                     separators=(',', ':')).encode()).hexdigest()


def freeze(source, destination):
    (train, _, test), skipped, digest = archive(source)
    if destination.exists():
        result = json.loads(destination.read_text())
        if result['archive_sha256'] != digest:
            raise ValueError('archive differs from frozen neural qualification')
        return result
    fitted = sequences(train, 12000)
    forbidden = {' '.join(r['fen'].split()[:4]) for r in fitted}
    train_fingerprint = fingerprint(fitted)
    del fitted
    prefixes = {tuple(g['moves'][:24]) for g in train}
    used = set()
    for path in (Path('research/v10/behavior-v1/manifest.json'), Path('research/v11/experiment-v1/manifest.json')):
        used.update(r['game'] for r in json.loads(path.read_text())['fixtures'])
    selected, counts = [], {}
    for side in chess.COLORS:
        count = 0
        for g in sorted(test, key=lambda g: hashlib.sha256(('tal11-neural-qualification-v1:'+game_id(g)).encode()).hexdigest()):
            gid, prefix = game_id(g), tuple(g['moves'][:24])
            if g['tal'] != side or gid in used or prefix in prefixes:
                continue
            board, own = chess.Board(), []
            for ply, u in enumerate(g['moves']):
                if ply >= 30 and board.turn == side and not board.is_game_over(claim_draw=True):
                    own.append({'game': gid, 'ply': ply, 'fen': board.fen(), 'actual': u,
                                'history': [m.uci() for m in board.move_stack], 'phase': phase(board),
                                'side': side, 'year': g['year'], 'result': g['result']})
                board.push_uci(u)
            starts = sorted(range(max(0, len(own)-5)), key=lambda i:
                hashlib.sha256((gid+':'+str(i)).encode()).hexdigest())
            for start in starts:
                segment = own[start:start+6]
                if (all(r['ply'] == segment[0]['ply']+2*i for i, r in enumerate(segment)) and
                    not any(' '.join(r['fen'].split()[:4]) in forbidden for r in segment)):
                    selected.extend(segment)
                    used.add(gid)
                    prefixes.add(prefix)
                    count += 1
                    break
            if count == 15:
                break
        counts['white' if side else 'black'] = count
        if count < 5:
            raise ValueError('insufficient disjoint games; do not weaken exclusions')
    result = {'protocol': 'tal11-neural-qualification-v1', 'archive_sha256': digest, 'skipped': skipped,
              'expected_training_fingerprint': train_fingerprint, 'games_per_color': counts,
              'selection': 'hash-selected games and contiguous six-own-turn segments; up to 15 games/color',
              'exclusions': 'prior v10/v11 evaluated games; all train opening prefixes; fitted exact positions; duplicate opening prefixes',
              'limits': 'New to the listed experiments; earlier research/pretraining exposure remains unknown.',
              'fixtures': selected}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, separators=(',', ':'))+'\n')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, default=Path('research/v11/assets/Tal.zip'))
    p.add_argument('--output', type=Path, default=Path('research/v11/neural-qualification-v1'))
    p.add_argument('--stage', choices=('freeze', 'evaluate'), default='freeze')
    p.add_argument('--checkpoint', type=Path)
    p.add_argument('--adapter', type=Path)
    p.add_argument('--training-manifest', type=Path)
    args = p.parse_args()
    manifest_path = args.output/'manifest.json'
    manifest = freeze(args.archive, manifest_path)
    if args.stage == 'freeze':
        print(json.dumps({'positions': len(manifest['fixtures']), 'games_per_color': manifest['games_per_color'],
                          'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest()}))
        return
    if not (args.checkpoint and args.adapter and args.training_manifest):
        p.error('evaluation requires checkpoint, adapter and training-manifest')
    training = json.loads(args.training_manifest.read_text())
    if (training['archive_sha256'] != manifest['archive_sha256'] or
            fingerprint(training['train']) != manifest['expected_training_fingerprint']):
        raise ValueError('trained data differs from the predeclared qualification exclusions')
    from research.v6_independent.foundation_loader import load
    from tal.v11_adapter import load_adapter
    from chessds_dsc.predictor import PositionInput
    import torch
    data = torch.load(args.adapter, map_location='cpu', weights_only=True)
    if data['archive_sha256'] != manifest['archive_sha256']:
        raise ValueError('adapter archive identity differs')
    ref = load(args.checkpoint, 'dsc-150m', threads=2)
    records = [{**r, 'policies': {}} for r in manifest['fixtures']]
    for name in ('baseline', 'candidate'):
        if name == 'candidate':
            load_adapter(ref, args.adapter)
        for i in range(0, len(records), 8):
            batch = records[i:i+8]
            predictions = ref.net.predict_batch([PositionInput(replay(r), time_control='classical') for r in batch])
            for r, pred in zip(batch, predictions, strict=True):
                r['policies'][name] = {'move': winner(pred.moves), 'nll': -math.log(max(pred.moves[r['actual']], 1e-12)),
                                       'probabilities': pred.moves}
    report = {'protocol': manifest['protocol'], 'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
              'adapter_sha256': hashlib.sha256(args.adapter.read_bytes()).hexdigest(),
              'metrics': {n: metrics(records, n) for n in ('baseline', 'candidate')},
              'paired': paired(records, 'candidate', 'baseline'), 'promoted': False,
              'limits': ['One frozen qualification; no tuning or candidate selection on these results.',
                         'Historical contexts explicitly classical; fast-mode authenticity not established.',
                         'Root-policy evidence only. Autonomous play and tactical negative checks still required.']}
    report['passed_historical_gate'] = (eligible(report['metrics']['candidate'], report['metrics']['baseline'])
        and report['paired']['nll_delta_game_bootstrap95'][1] < 0)
    (args.output/'decisions.jsonl').write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in records))
    (args.output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
