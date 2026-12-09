"""Opening-frequency audit: client-repeat bug and observed Tal count calibration."""
from collections import Counter
import argparse
import hashlib
import json
import math
from pathlib import Path
import random

import chess
from tal.v10_book import historical_choice
from bot.book import key


def previous(data,b,seed=None):
    entries=data['white' if b.turn else 'black'].get(key(b),{})
    usable={u:n for u,n in entries.items() if n>0 and chess.Move.from_uci(u) in b.legal_moves}
    cutoff=max(2,.12*max(usable.values()))
    options=sorted(u for u,n in usable.items() if n>=cutoff) or sorted(usable)
    text=b.root().fen()+'|'+' '.join(m.uci() for m in b.move_stack)+'|'+key(b)
    if seed is not None:text+='|'+str(seed)
    h=2166136261
    for c in text:h=((h^ord(c))*16777619)&0xffffffff
    weights=[usable[u]**.75 for u in options];point=(h+.5)/4294967296*sum(weights)
    for u,w in zip(options,weights,strict=True):
        point-=w
        if point<=0:return u
    return options[-1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('research/v10/behavior-v1/repertoire-report.json'))
    args=parser.parse_args()
    data=json.loads(Path('book-tal.json').read_text());report=[]
    seeds=[hashlib.sha256(('tal10-game:'+str(i)).encode()).hexdigest()[:32] for i in range(4096)]
    for line in ('','e2e4','d2d4','g1f3','e2e4 c7c5 g1f3'):
        b=chess.Board()
        for u in line.split():b.push_uci(u)
        raw=data['white' if b.turn else 'black'][key(b)]
        counts={u:n for u,n in raw.items() if n>0 and chess.Move.from_uci(u) in b.legal_moves}
        target={u:n/sum(counts.values()) for u,n in counts.items()}
        old_contexts=Counter(previous(data,b) for _ in seeds)
        old_seeded=Counter(previous(data,b,s) for s in seeds)
        new=Counter(historical_choice(data,b,s) for s in seeds)
        def summarize(c):
            p={u:c[u]/len(seeds) for u in counts}
            return {'counts':dict(c),'frequencies':p,'unique_moves':len(c),
                    'tv_from_observed_tal':.5*sum(abs(p[u]-target[u]) for u in counts),
                    'entropy_nats':-sum(v*math.log(v) for v in p.values() if v)}
        assert all(historical_choice(data,b,s)==historical_choice(data,b,s) for s in seeds[:16])
        result={'prefix':line,'fen':b.fen(),'observed_tal_counts':counts,'observed_tal_frequencies':target,
                'previous_fresh_client_contexts':summarize(old_contexts),
                'previous_sampler_if_given_seeds':summarize(old_seeded),'updated_game_seeded':summarize(new)}
        assert result['updated_game_seeded']['tv_from_observed_tal']<.04
        assert result['updated_game_seeded']['unique_moves']>1
        report.append(result)
    args.output.parent.mkdir(exist_ok=True,parents=True)
    args.output.write_text(json.dumps({'simulated_games_per_position':len(seeds),
          'positions':report,'limits':['Frequency calibration against the same pinned opening book, not out-of-book generalization.',
                                    'Simulated game seeds are not 4096 played games.',
                                    'No fake mistakes, move-time randomization, or platform detector tests.']},indent=2)+'\n')
    print(json.dumps({r['prefix'] or 'start':{'before_tv':r['previous_fresh_client_contexts']['tv_from_observed_tal'],
          'after_tv':r['updated_game_seeded']['tv_from_observed_tal'],'after':r['updated_game_seeded']['counts']} for r in report},indent=2))


if __name__=='__main__':main()
