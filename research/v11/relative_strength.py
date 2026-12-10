"""Bounded paired v10/v11 clock matches; relative performance, not site Elo."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import chess

from research.v6_independent.arena import OPENINGS
from research.v11.clock_arena import play


STARTS = {**OPENINGS,
          'english_symmetrical': 'c4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7 Nf3 Nf6',
          'caro_kann_classical': 'e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6 h4 h6'}


def elo_offset(score):
    if score <= 0:
        return '-inf'
    if score >= 1:
        return '+inf'
    return 400*math.log10(score/(1-score))


def summarize(planned, games, alpha=.05):
    if not planned or len({p['name'] for p in planned}) != len(planned):
        raise ValueError('uncertainty units must be distinct opening pairs')
    lower, upper, finished, counts, pairs_done = [], [], [], {}, 0
    all_recorded = True
    for pair in planned:
        lo = hi = 0.
        complete = True
        for side in chess.COLORS:
            key = pair['name']+'-'+('white' if side else 'black')
            g = games.get(key)
            if g is None or g['result'] == '*':
                hi += 1.
                complete = False
                all_recorded &= g is not None
                category = 'pending' if g is None else 'unfinished'
            else:
                score = .5 if g['result'] == '1/2-1/2' else float((g['result'] == '1-0') == side)
                lo += score
                hi += score
                finished.append(score)
                category = 'draw' if score == .5 else 'win' if score else 'loss'
            counts[category] = counts.get(category, 0)+1
        pairs_done += complete
        lower.append(lo/2)
        upper.append(hi/2)
    n = len(planned)
    low, high = sum(lower)/n, sum(upper)/n
    # Each opening pair is one bounded observation. This intentionally avoids
    # treating the two games or overlapping decision windows as independent.
    epsilon = math.sqrt(math.log(2/alpha)/(2*n))
    interval = [max(0., low-epsilon), min(1., high+epsilon)]
    return {'planned_opening_pairs': n, 'complete_opening_pairs': pairs_done,
            'games': counts, 'score_completion_bounds': [low, high],
            'conservative_pair_score95': interval,
            'relative_performance_elo': elo_offset(low) if low == high else None,
            'relative_performance_elo95': [elo_offset(v) for v in interval],
            'gain_supported_on_this_suite': all_recorded and interval[0] > .5,
            'uncertainty_method': 'Two-sided Hoeffding bound on opening-pair scores; unfinished/pending outcomes retain [0,1] bounds.',
            'limits': ['Offsets are relative to frozen v10 under this arena protocol, never Chess.com, Lichess or FIDE ratings.',
                       'Confidence interpretation assumes independent opening-pair observations; eight chosen families are a narrow suite.',
                       'Small pilots can remain inconclusive even with a positive point estimate.',
                       'No learned adapter, Tal identity or platform detection result is inferred.']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint', type=Path, required=True)
    p.add_argument('--mode', choices=('bullet', 'rapid'), required=True)
    p.add_argument('--pairs', type=int, default=8)
    p.add_argument('--max-game-seconds', type=int, required=True)
    p.add_argument('--output', type=Path, default=Path('research/v11/relative-strength-v1'))
    p.add_argument('--report-only', action='store_true')
    args = p.parse_args()
    if not 1 <= args.pairs <= 8 or not 30 <= args.max_game_seconds <= 900:
        p.error('exceeds bounded pilot settings')
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output/(args.mode+'-manifest.json')
    planned = [{'name': name, 'moves': moves.split()} for name, moves in list(STARTS.items())[:args.pairs]]
    for r in planned:
        b = chess.Board()
        for san in r['moves']:
            b.push_san(san)
    manifest = {'protocol': 'tal11-relative-strength-v1', 'mode': args.mode, 'starts': planned,
                'max_game_seconds': args.max_game_seconds, 'checkpoint_sha256': hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
                'source_sha256': {s: hashlib.sha256(Path(s).read_bytes()).hexdigest()
                                  for s in ('tal/v10_policy.py', 'tal/v11_policy.py', 'tal/v11_tactics.py', 'research/v11/clock_arena.py')},
                'baseline_commit': '36b602851acc86b8caed047578d900c9366838e2',
                'comparison': 'v10', 'adapter': None, 'clocks_start_after_fixed_prefix': True}
    if path.exists():
        if json.loads(path.read_text()) != manifest:
            raise ValueError('resume configuration differs; do not overwrite frozen experiment')
    else:
        path.write_text(json.dumps(manifest, indent=2)+'\n')
    games = {}
    def report():
        r = summarize(planned, games)
        (args.output/(args.mode+'-report.json')).write_text(json.dumps(r, indent=2)+'\n')
        counts = r['games']
        lines = ['# '+args.mode.title()+' relative-strength pilot', '',
                 'Frozen v10 versus current unadapted v11, paired opening positions and colors, enforced clocks.',
                 'This is a fixed-suite relative-performance experiment, not a Chess.com/Lichess/FIDE rating calibration.', '',
                 f"Planned: {2*len(planned)} games / {len(planned)} opening pairs.",
                 f"Current: {counts.get('win',0)} wins, {counts.get('draw',0)} draws, {counts.get('loss',0)} losses, {counts.get('unfinished',0)} unfinished, {counts.get('pending',0)} pending.", '',
                 f"Score completion bounds: {r['score_completion_bounds']}.",
                 f"Relative performance Elo point estimate: {r['relative_performance_elo']}.",
                 f"Conservative relative Elo interval: {r['relative_performance_elo95']}.",
                 f"Gain supported on this suite: {r['gain_supported_on_this_suite']}.", '',
                 'A null point estimate means some planned outcomes are still unknown. No capped game is discarded or scored as a draw.',
                 'The pair-level concentration interval is conservative under its independence assumption; the small chosen opening suite limits generalization.',
                 'The trained Tal adapter is not used in this pilot. Historical move/sequence fidelity is assessed separately.',
                 'No platform detector test or exact Tal-replication claim follows from any result.', '']
        (args.output/(args.mode+'-REPORT.md')).write_text('\n'.join(lines))
        return r
    for pair in planned:
        for side in chess.COLORS:
            key = pair['name']+'-'+('white' if side else 'black')
            file = args.output/(args.mode+'-'+key+'.json')
            if file.exists():
                games[key] = json.loads(file.read_text())
                g = games[key]
                if (g.get('comparison') != 'v10' or g['mode'] != args.mode or
                        g['conditioned_white'] != side or g.get('seed_tag') != pair['name']):
                    raise ValueError('record belongs to a different experiment')
            elif not args.report_only:
                record, pgn = play(args.checkpoint, args.mode, side, args.max_game_seconds,
                                   comparison='v10', prefix=pair['moves'], seed_tag=pair['name'])
                file.write_text(json.dumps(record, separators=(',', ':'))+'\n')
                file.with_suffix('.pgn').write_text(pgn)
                games[key] = record
                print(json.dumps({'mode': args.mode, 'pair': key, 'result': record['result'],
                                  'termination': record['termination']}), flush=True)
                report()
    print(json.dumps(report(), indent=2), flush=True)


if __name__ == '__main__':
    main()
