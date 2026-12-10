"""Verify collected v11 evidence and publish an honest, reproducible status report."""
import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
from pathlib import Path

import chess
import chess.pgn
import numpy as np

from research.v11.benchmark import replay


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_decisions(path, fixtures):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    expected = {(r['game'], r['ply']): r for r in fixtures}
    seen = set()
    for r in rows:
        key = r['game'], r['ply']
        if key in seen or key not in expected:
            raise ValueError('duplicate or unfrozen decision')
        seen.add(key)
        if any(r[k] != expected[key][k] for k in ('fen', 'actual', 'history')):
            raise ValueError('fixture evidence differs')
        b = replay(r)
        legal = {m.uci() for m in b.legal_moves}
        for result in r['policies'].values():
            p = result['probabilities']
            if (set(p) != legal or result['move'] not in legal or
                    not all(np.isfinite(v) and v >= 0 for v in p.values()) or abs(sum(p.values())-1) > 2e-6):
                raise ValueError('illegal move or invalid native distribution')
    return rows


def historical_gate(report, name):
    base, candidate = report['metrics']['v10'], report['metrics'][name]
    reasons = []
    if candidate['nll'] > base['nll']-.005:
        reasons.append('NLL improvement below .005')
    if candidate['exact'] < base['exact']:
        reasons.append('fewer historical moves matched')
    for k in ('3', '5'):
        if candidate['sequences'][k]['exact'] < base['sequences'][k]['exact']:
            reasons.append(k+'-decision sequence regression')
    for ph, row in base['by_phase'].items():
        if candidate['by_phase'][ph]['exact']/row['positions'] < row['exact']/row['positions']-.02:
            reasons.append(ph+' match regression beyond 2 pp')
    interval = report['paired'][name]['nll_delta_game_bootstrap95']
    if interval[1] >= 0:
        reasons.append('game-bootstrap NLL interval does not establish an improvement')
    return {'passed': not reasons, 'reasons': reasons}


def autonomous(directory):
    games, timings, evidence = [], defaultdict(list), []
    for path in sorted(directory.glob('*.json')):
        if path.name.endswith('-summary.json'):
            continue
        r = json.loads(path.read_text())
        pgn = path.with_suffix('.pgn')
        # A standalone PGN needs one trailing newline; normalize only EOF
        # whitespace before hashing the Git evidence copy.
        text = pgn.read_text().rstrip()+'\n'
        pgn.write_text(text)
        g = chess.pgn.read_game(io.StringIO(text))
        if g is None or g.errors or g.headers['Result'] != r['result']:
            raise ValueError('arena PGN/result mismatch')
        board = g.board()
        moves = list(g.mainline_moves())
        for m in moves:
            if m not in board.legal_moves or board.is_game_over(claim_draw=False):
                raise ValueError('illegal autonomous game')
            board.push(m)
        if len(moves) != r['plies']:
            raise ValueError('arena ply count differs')
        lookup = {d['ply']: d for d in r['decisions']}
        board = g.board()
        for i, m in enumerate(moves):
            if i in lookup:
                d = lookup[i]
                if d['fen'] != board.fen() or d['move'] != m.uci():
                    raise ValueError('arena decision/PGN differs')
                timings[(r['mode'], 'v11' if d['v11'] else 'v10', d['source'])].append(d['elapsed_ms'])
            board.push(m)
        if r['result'] == '*':
            outcome = 'unfinished'
        elif r['result'] == '1/2-1/2':
            outcome = 'draw'
        else:
            won = (r['result'] == '1-0') == r['v11_white']
            outcome = 'win' if won else 'loss'
        games.append({k: v for k, v in r.items() if k != 'decisions'} | {'v11_outcome': outcome})
        evidence.extend([{'path': str(path), 'sha256': sha(path)}, {'path': str(pgn), 'sha256': sha(pgn)}])
    modes = {}
    for mode in ('bullet', 'blitz', 'rapid', 'classical'):
        rr = [g for g in games if g['mode'] == mode]
        counts = Counter(g['v11_outcome'] for g in rr)
        modes[mode] = {'games': len(rr), **dict(counts), 'complete': len(rr) == 4,
                       'finished_score': counts['win']+.5*counts['draw'],
                       'finished_games': len(rr)-counts['unfinished']}
    latency = [{'mode': mode, 'version': version, 'source': source, 'moves': len(values),
                'p50_ms': float(np.median(values)), 'p95_ms': float(np.quantile(values, .95))}
               for (mode, version, source), values in sorted(timings.items())]
    return {'modes': modes, 'games': games, 'latency': latency, 'evidence': evidence}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('research/v11'))
    args = p.parse_args()
    root = args.root
    experiment = root/'experiment-v1'
    manifest = json.loads((experiment/'manifest.json').read_text())
    index = [{'path': str(experiment/'manifest.json'), 'sha256': sha(experiment/'manifest.json')}]
    reports = {}
    for role in ('development', 'qualification'):
        raw, report_path = experiment/(role+'.jsonl'), experiment/(role+'-report.json')
        if not raw.exists():
            shards = sorted(experiment.glob(role+'-[0-9][0-9].jsonl'))
            if shards:
                raw.write_text(''.join(p.read_text() for p in shards))
        if not raw.exists() or not report_path.exists():
            continue
        selected = [r for r in manifest['fixtures'] if r['role'] == role]
        rows = verify_decisions(raw, selected)
        report = json.loads(report_path.read_text())
        if len(rows) != len(selected) or report['fixture_manifest_sha256'] != sha(experiment/'manifest.json'):
            raise ValueError('incomplete or changed historical evidence')
        reports[role] = report
        for start in range(0, len(rows), 6):
            path = experiment/(role+'-'+str(start//6+1).zfill(2)+'.jsonl')
            path.write_text(''.join(json.dumps(r, separators=(',', ':'))+'\n' for r in rows[start:start+6]))
            index.append({'path': str(path), 'sha256': sha(path), 'decisions': min(6, len(rows)-start)})
        index.append({'path': str(report_path), 'sha256': sha(report_path)})
    arena = autonomous(root/'arena-v1')
    neural_path = root/'neural-v1/report.json'
    neural = json.loads(neural_path.read_text()) if neural_path.exists() else None
    qualified = reports.get('qualification')
    gates = {name: historical_gate(qualified, name) for name in ('v11', 'v11_classical_input')} if qualified else {}
    complete = bool(qualified and all(r['complete'] for r in arena['modes'].values()) and neural and 'final' in neural)
    # Historical success alone never promotes a candidate. The neural model
    # has its own independent qualification and tactical checks still to pass.
    summary = {'status': 'bounded experiments complete' if complete else 'evidence collection incomplete',
               'promoted': False, 'historical_gates': gates, 'arena': arena,
               'neural': neural, 'limits': ['No platform detection measurement or calibrated Elo.',
                                           'Small unrated, capped arena; neural exports require separate qualification.']}
    (root/'summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    index.extend(arena['evidence'])
    if neural_path.exists():
        index.append({'path': str(neural_path), 'sha256': sha(neural_path)})
        for name in ('artifact.zip', 'provenance.json'):
            path = root/'neural-v1'/name
            if path.exists():
                index.append({'path': str(path), 'sha256': sha(path)})
    (root/'INDEX.json').write_text(json.dumps({'files': index}, indent=2)+'\n')
    lines = ['# Tal v11 measured status', '', '**'+summary['status']+'. No live promotion.**', '',
             'The first candidate changes search and model input context; its foundation weights remain frozen.',
             'A separate neural adaptation experiment is reported independently.',
             'Later tactical-proof and conditional-reply client changes are documented in README.md; these frozen scores do not evaluate them.', '',
             '| Sample | Policy | Tal matches | Move NLL | Exact 3-decision sequences | Exact 5-decision sequences |',
             '|---|---|---:|---:|---:|---:|']
    for role, report in reports.items():
        for name, row in report['metrics'].items():
            seq = row['sequences']
            lines.append(f"| {role} | {name} | {row['exact']}/{row['positions']} | {row['nll']:.5f} | {seq['3']['exact']}/{seq['3']['windows']} | {seq['5']['exact']}/{seq['5']['windows']} |")
    lines += ['', '## Qualification gates', '']
    lines += [f"- {name}: {'passed historical screen only' if g['passed'] else '; '.join(g['reasons'])}." for name, g in gates.items()] or ['Qualification pending.']
    lines += ['', '## Autonomous games', '', '| Mode | Wins | Draws | Losses | Unfinished |', '|---|---:|---:|---:|---:|']
    for mode, r in arena['modes'].items():
        lines.append(f"| {mode} | {r.get('win',0)} | {r.get('draw',0)} | {r.get('loss',0)} | {r.get('unfinished',0)} |")
    lines += ['', 'Unfinished games remain unadjudicated. These unrated games establish no platform/FIDE Elo.', '']
    mode_path = root/'mode-holdout-v1/report.json'
    if mode_path.exists():
        mode_report = json.loads(mode_path.read_text())
        lines += ['', '## Separate native context ablation', '',
                  '| Event category | Games | Positions | Classical matches | Mode matches |',
                  '|---|---:|---:|---:|---:|']
        for mode, r in mode_report['results'].items():
            if r.get('metrics'):
                lines.append(f"| {mode} | {r['games']} | {r['positions']} | {r['metrics']['classical']['exact']} | {r['metrics']['conditioned']['exact']} |")
        lines += ['', 'Small held-out native-context pilot, not mode-specific neural training or a release. Rapid has one game; population uncertainty cannot be estimated. See mode-holdout-v1/REPORT.md.', '']
    clock_files = sorted((root/'clock-ablation-v1').glob('*.json'))
    if clock_files:
        lines += ['', '## Parent-enforced clock games', '',
                  '| Mode | Mode context color | Clock | Result | Termination |',
                  '|---|---|---|---|---|']
        for path in clock_files:
            r = json.loads(path.read_text())
            lines.append(f"| {r['mode']} | {'White' if r['conditioned_white'] else 'Black'} | {r['initial_s']:g}+{r['increment_s']:g} | {r['result']} | {r['termination']} |")
        lines += ['', 'Current search, selected-mode versus classical input, no learned adapter. Startup excluded; clocks include local inference and IPC. Caps remain unfinished; these pairs establish no Elo.', '']
    relative_files = sorted((root/'relative-strength-v1').glob('*-report.json'))
    if relative_files:
        lines += ['', '## Separate v11 versus v10 clocked pilot', '',
                  '| Mode | Wins | Draws | Losses | Pending / unfinished | Relative performance Elo | Gain established on suite |',
                  '|---|---:|---:|---:|---:|---|---|']
        for path in relative_files:
            r = json.loads(path.read_text()); c = r['games']
            mode = path.name.removesuffix('-report.json')
            point = r['relative_performance_elo']
            point = f'{point:.2f}' if isinstance(point, (int, float)) else str(point)
            lines.append(f"| {mode} | {c.get('win',0)} | {c.get('draw',0)} | {c.get('loss',0)} | {c.get('pending',0)+c.get('unfinished',0)} | {point} | {r['gain_supported_on_this_suite']} |")
        lines += ['', 'Offsets are relative to frozen v10 under the fixed opening/clock protocol, not calibrated website ratings. Pair-level uncertainty can be very wide. No learned adapter is used. See CLAIM-STATUS.md.', '']
    lines += ['', '## Neural adaptation', '']
    if neural:
        lines.append(f"{neural['train_positions']} training positions; {neural['validation_positions']} development positions; selected step {neural['selected_step']}.")
        if 'final' in neural:
            lines += ['', f"Training completed {neural['completed_steps']} steps in {neural['elapsed_s']} seconds; budget stop: {neural['budget_stop']}.", '',
                      '| Development metric | Frozen foundation | Final trained state |',
                      '|---|---:|---:|']
            base, final = neural['baseline'], neural['final']['metrics']
            lines.append(f"| Tal move matches | {base['exact']}/{base['positions']} | {final['exact']}/{final['positions']} |")
            for k in ('3', '5'):
                b, c = base['sequences'][k], final['sequences'][k]
                lines.append(f"| Exact {k}-decision sequences | {b['exact']}/{b['windows']} | {c['exact']}/{c['windows']} |")
            lines.append(f"| Move NLL (lower is better) | {base['nll']:.6f} | {final['nll']:.6f} |")
            if neural['selected_step'] == 0:
                lines += ['', 'No snapshot passed the predeclared selection gate. No candidate checkpoint was exported or deployed. The frozen independent neural qualification remains unused. A small NLL improvement does not compensate for fewer exact moves and sequences.', '']
            else:
                lines += ['', 'A retained checkpoint still needs independent qualification and tactical/strength validation.', '']
        else:
            lines.append('Neural final report pending.')
    else:
        lines.append('Neural run pending. No learned improvement claimed.')
    lines += ['', '## Reference and limits', '',
              'The Insights reference covers 69,039 Tal moves from 1,927 completed training games. Clock and TimeControl fields are absent. A later Event-header audit identifies historical Blitz/Rapid categories; see event-mode-reference.md for separate training-cohort profiles and their limits. No exact timing or Bullet profile is inferred.',
              'A new 180-position/30-game neural qualification suite is frozen in neural-qualification-v1/manifest.json. It has not yet evaluated the learned checkpoint; see qualify_neural.py.',
              'Game-level confidence intervals and prior research/pretraining exposure limitations remain in the JSON reports.',
              'Evidence shard ordering and exact hashes are recorded in INDEX.json. No undetectability claim is supported.', '']
    (root/'REPORT.md').write_text('\n'.join(lines))
    print(json.dumps({'status': summary['status'], 'historical_gates': gates, 'evidence_files': len(index)}))


if __name__ == '__main__':
    main()
