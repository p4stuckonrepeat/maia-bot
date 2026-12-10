"""Paired Insights-style diagnosis on identical historical development positions.

No accuracy quota, detector surrogate, or feedback from qualification labels.
The target is Tal's actual decision in the same position, not aggregate GM rates.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np

from research.v11.benchmark import replay
from research.v11.insights import observe


METRICS = ('quiet', 'check', 'capture', 'quiet_pressure_gain_ge2',
           'geometric_material_offer', 'same_piece_followup',
           'immediate_own_move_reversal', *('piece_'+p for p in
            ('pawn', 'knight', 'bishop', 'rook', 'queen', 'king')))


def summarize(rows, name):
    groups = defaultdict(list)
    for r in rows:
        groups['all'].append(r)
        groups['phase:'+r['phase']].append(r)
    out = {}
    for group, rr in sorted(groups.items()):
        games = sorted({r['game'] for r in rr})
        rng = np.random.default_rng(110031)
        bootstrap = rng.integers(len(games), size=(1000, len(games)))
        record = {'positions': len(rr), 'games': len(games), 'metrics': {}}
        for metric in METRICS:
            a = np.array([[sum(r['actual_features'][metric] for r in rr if r['game'] == g),
                           sum(r['features'][name][metric] for r in rr if r['game'] == g),
                           sum(r['game'] == g for r in rr)] for g in games], dtype=float)
            totals = a.sum(0)
            samples = a[bootstrap].sum(1)
            interval = np.quantile((samples[:, 1]-samples[:, 0])/samples[:, 2], [.025, .975])
            record['metrics'][metric] = {
                'tal_count': int(totals[0]), 'policy_count': int(totals[1]),
                'tal_rate': float(totals[0]/totals[2]), 'policy_rate': float(totals[1]/totals[2]),
                'paired_rate_delta': float((totals[1]-totals[0])/totals[2]),
                'game_bootstrap95': interval.tolist()}
        pieces = [record['metrics']['piece_'+p] for p in ('pawn', 'knight', 'bishop', 'rook', 'queen', 'king')]
        record['piece_distribution_total_variation'] = .5*sum(abs(r['paired_rate_delta']) for r in pieces)
        out[group] = record
    missed = [r for r in rows if r['policies'][name]['move'] != r['actual']]
    scored = [r for r in missed if r['policies'][name]['stats'].get('root_scores')]
    out['candidate_coverage'] = {
        'missed_historical_moves': len(missed), 'misses_with_completed_root_scores': len(scored),
        'actual_move_not_in_scored_roots': sum(r['actual'] not in r['policies'][name]['stats']['root_scores'] for r in scored),
        'note': 'Scored roots are not the complete legal support; unscored moves retain native probability. This is a coverage diagnosis, not a proof a wider pool improves play.'}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, default=Path('research/v11/experiment-v1/development.jsonl'))
    p.add_argument('--output', type=Path, default=Path('research/v11/style-diagnostics.json'))
    args = p.parse_args()
    if args.input.exists():
        sources = [args.input]
    else:
        sources = sorted(args.input.parent.glob('development-*.jsonl'))
    if not sources:
        raise ValueError('missing development evidence')
    rows = [json.loads(line) for path in sources for line in path.read_text().splitlines()]
    if any(r.get('role') != 'development' for r in rows):
        raise ValueError('style diagnosis must not tune using qualification labels')
    for r in rows:
        board = replay(r)
        r['actual_features'] = observe(board, r['actual'])
        r['features'] = {name: observe(board, choice['move']) for name, choice in r['policies'].items()}
    report = {'protocol': 'tal11-paired-style-diagnostics-v1',
              'inputs': [{'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()} for path in sources],
              'policies': {name: summarize(rows, name) for name in rows[0]['policies']},
              'limits': ['Development evidence only, not a new independent test or improvement claim.',
                         'Same positions control the position mix. Full-game plans still require autonomous evidence.',
                         'Offers are geometric exposure, not verified sound sacrifices or compensation.',
                         'Quiet/check/capture rates are descriptive, not quotas for move selection.',
                         'Confidence intervals may be wide; no CAPS, ACPL, human score, rating or detection inference.']}
    args.output.write_text(json.dumps(report, indent=2)+'\n')
    lines = ['# Tal v11 paired style diagnosis', '',
             'Development positions only. Each policy is compared with Tal in exactly the same positions.', '',
             '| Metric | Actual Tal | v10 | v11 | v11 classical input |', '|---|---:|---:|---:|---:|']
    for metric in METRICS:
        vals = [report['policies'][n]['all']['metrics'][metric] for n in ('v10', 'v11', 'v11_classical_input')]
        lines.append('| '+metric+' | '+f"{100*vals[0]['tal_rate']:.2f}%"+' | '+' | '.join(f"{100*v['policy_rate']:.2f}%" for v in vals)+' |')
    lines += ['', '## Candidate coverage', '']
    for name in ('v11', 'v11_classical_input'):
        d = report['policies'][name]['candidate_coverage']
        lines.append(f"- {name}: {d['actual_move_not_in_scored_roots']}/{d['misses_with_completed_root_scores']} misses with completed search scores had Tal's actual move outside the scored roots.")
    lines += ['', 'This supports examining the Tal-trained prior and candidate coverage. It does not justify choosing arbitrary alternatives, always widening search, or adding sacrifice bonuses.',
              'The next learning experiment already uses real Tal sequences; it must demonstrate held-out gains before integration.',
              'Phase-specific rates, game-level uncertainty, and source hashes are in style-diagnostics.json.',
              'This diagnosis establishes neither an improvement nor platform undetectability.', '']
    args.output.with_suffix('.md').write_text('\n'.join(lines))
    print(json.dumps({n: report['policies'][n]['candidate_coverage'] for n in ('v11', 'v11_classical_input')}))


if __name__ == '__main__':
    main()
