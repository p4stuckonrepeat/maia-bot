"""Frozen event-labeled fast-mode comparison on games excluded from adaptation."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import zipfile

import chess
import chess.pgn

from research.v10.fit_style import archive
from research.v11.benchmark import metrics, paired, replay, winner
from tal.protocol import game_id
from tal.v10_style import phase


def write_shards(destination, rows):
    files = []
    for start in range(0, len(rows), 6):
        path = destination/('decisions-'+str(start//6+1).zfill(2)+'.jsonl')
        path.write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in rows[start:start+6]))
        files.append({'path': path.name, 'rows': len(rows[start:start+6]),
                      'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    (destination/'INDEX.json').write_text(json.dumps({'ordered_decision_shards': files}, indent=2)+'\n')


def freeze(source, destination):
    (train, validation, test), _, digest = archive(source)
    if destination.exists():
        r = json.loads(destination.read_text())
        if r['archive_sha256'] != digest:
            raise ValueError('frozen archive differs')
        return r
    available = {game_id(g): g for g in [*validation, *test]}
    used = {game_id(g) for g in train}
    for path in ('research/v10/behavior-v1/manifest.json', 'research/v11/experiment-v1/manifest.json',
                 'research/v11/neural-qualification-v1/manifest.json'):
        used.update(r['game'] for r in json.loads(Path(path).read_text())['fixtures'])
    with zipfile.ZipFile(source) as z:
        text = '\n'.join(z.read(n).decode('latin-1') for n in z.namelist() if n.lower().endswith('.pgn'))
    stream, labeled = io.StringIO(text), {}
    while True:
        pos = stream.tell()
        h = chess.pgn.read_headers(stream)
        if h is None:
            break
        match = re.search(r'\b(blitz|rapid)\b', h.get('Event', ''), re.I)
        if not match:
            continue
        stream.seek(pos)
        g = chess.pgn.read_game(stream)
        side = next((c for c, name in ((True, 'White'), (False, 'Black'))
                     if g.headers.get(name, '').split(',')[0].strip().lower() == 'tal'), None)
        if side is None or g.errors:
            continue
        item = {'tal': side, 'moves': [m.uci() for m in g.mainline_moves()]}
        gid = game_id(item)
        if gid in available and gid not in used:
            labeled[gid] = (available[gid], match.group(1).lower(), h.get('Event', ''))
    fixtures = []
    for gid, (g, mode, event) in sorted(labeled.items()):
        board, own = chess.Board(), []
        for ply, u in enumerate(g['moves']):
            if ply >= 24 and board.turn == g['tal'] and not board.is_game_over(claim_draw=True):
                own.append({'game': gid, 'mode': mode, 'event': event, 'ply': ply, 'fen': board.fen(),
                            'actual': u, 'phase': phase(board), 'history': [m.uci() for m in board.move_stack]})
            board.push_uci(u)
        starts = sorted(range(max(0, len(own)-5)), key=lambda i:
                        hashlib.sha256((gid+':mode-segment:'+str(i)).encode()).hexdigest())
        for i in starts:
            segment = own[i:i+6]
            if all(r['ply'] == segment[0]['ply']+2*j for j, r in enumerate(segment)):
                fixtures.extend(segment)
                break
    report = {'protocol': 'tal11-event-mode-holdout-v1', 'archive_sha256': digest, 'fixtures': fixtures,
              'exclusions': 'all adaptation train games and previously frozen v10/v11/neural qualification games',
              'limits': 'Event category only, no exact clocks; upstream pretraining and older research overlap unknown.'}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, separators=(',', ':'))+'\n')
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, default=Path('research/v11/assets/Tal.zip'))
    p.add_argument('--output', type=Path, default=Path('research/v11/mode-holdout-v1'))
    p.add_argument('--checkpoint', type=Path)
    args = p.parse_args()
    manifest_path = args.output/'manifest.json'
    manifest = freeze(args.archive, manifest_path)
    if not args.checkpoint:
        print(json.dumps({mode: {'games': len({r['game'] for r in manifest['fixtures'] if r['mode'] == mode}),
                                 'positions': sum(r['mode'] == mode for r in manifest['fixtures'])}
                          for mode in ('blitz', 'rapid')}))
        return
    from research.v6_independent.foundation_loader import load
    from chessds_dsc.predictor import PositionInput
    ref = load(args.checkpoint, 'dsc-150m', threads=2)
    rows = []
    for r in manifest['fixtures']:
        board = replay(r)
        preds = ref.net.predict_batch([PositionInput(board, time_control=m) for m in ('classical', r['mode'])])
        policies = {name: {'move': winner(pred.moves), 'nll': -math.log(max(pred.moves[r['actual']], 1e-12)),
                           'probabilities': pred.moves, 'native_context': pred.inputs.time_control}
                    for name, pred in zip(('classical', 'conditioned'), preds, strict=True)}
        rows.append({**r, 'policies': policies})
    results = {}
    for mode in ('blitz', 'rapid'):
        subset = [r for r in rows if r['mode'] == mode]
        n = len({r['game'] for r in subset})
        results[mode] = {'games': n, 'positions': len(subset), 'adequate_for_promotion': False}
        if subset:
            results[mode].update(metrics={name: metrics(subset, name) for name in ('classical', 'conditioned')},
                                 paired=paired(subset, 'conditioned', 'classical'))
            if n < 2:
                # Resampling one game cannot estimate population uncertainty.
                for key in ('top1_delta_game_bootstrap95', 'nll_delta_game_bootstrap95'):
                    results[mode]['paired'][key] = None
                results[mode]['uncertainty_warning'] = 'One game: no meaningful game-bootstrap interval.'
    report = {'protocol': manifest['protocol'], 'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
              'checkpoint_sha256': hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
              'results': results, 'learned_adapter_used': False,
              'limits': ['Native context ablation only; not mode-specific neural training.',
                         'Very small remaining cohorts: overlapping sequence windows do not create independent games.',
                         'No tuning on these outcomes, no release/strength/detection claim.']}
    (args.output/'decisions.jsonl').write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in rows))
    write_shards(args.output, rows)
    (args.output/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
