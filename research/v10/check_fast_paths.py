"""Targeted latency diagnostic for selector-equivalent neural early exits."""
import argparse
import json
from pathlib import Path
import time
from unittest.mock import patch

import chess
from tal.v10_policy import TalSearch, rank_invariant_winner, immediate_choice
from tal.v10_style import HistoricalStyle


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--checkpoint', type=Path, required=True)
    a.add_argument('--cache', type=Path, required=True)
    a.add_argument('--out', type=Path, required=True)
    args = a.parse_args()
    rows = json.loads((args.cache/'validation.json').read_text())
    gated = [r for r in rows if rank_invariant_winner(dict(zip(r['moves'],r['probabilities'],strict=True))) is not None]
    from research.v6_independent.foundation_loader import load
    ref = load(args.checkpoint,'dsc-150m',threads=2)
    baseline, fast = TalSearch(ref,HistoricalStyle(),'rapid'), TalSearch(ref,HistoricalStyle(),'rapid')
    results = []
    for r in gated:
        b = chess.Board()
        for u in r['history']:
            b.push_uci(u)
        if immediate_choice(b)[0] is not None:
            continue
        with patch('tal.v10_policy.rank_invariant_winner',return_value=None):
            p = baseline.weights(b)
        q = fast.weights(b)
        previous, current = min(p,key=lambda u:(-p[u],u)), min(q,key=lambda u:(-q[u],u))
        assert previous == current
        assert fast.last_stats.get('fast_path') == 'policy_rank_invariant'
        results.append({'game':r['game'],'fen':b.fen(),'same_move':current,
                        'baseline_search':baseline.last_stats,'fast_search':fast.last_stats})
        print(json.dumps(results[-1]),flush=True)
        if len(results) >= 6:
            break
    report={'kind':'targeted development latency diagnostic','positions_screened':len(rows),
            'rank_invariant_roots':len(gated),'timed_cases':len(results),
            'all_timed_choices_match':all(r['same_move'] for r in results),
            'cases':results,
            'proof':'With candidate scores in [0,1] and correction range C, p0 > exp(C)*p1 implies q0 > qi for both adjusted candidates and unadjusted outside moves. C=2.5 is shared by the gate and the actual correction.',
            'limits':['The gate preserves the existing bounded selector winner, not objective chess correctness.',
                      'Six eligible development cases are a latency diagnostic, not a new strength or style benchmark.',
                      'CPU compute times exclude network and browser delays.']}
    args.out.write_text(json.dumps(report,indent=2)+'\n')


if __name__ == '__main__':
    main()
