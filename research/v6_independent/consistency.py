"""Measure move repeatability on completed historical games, never via HTTP."""
import argparse
from copy import copy
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import chess
import chess.pgn
import numpy as np
from research.v6_independent.split_guard import digest, identify, RESULTS

SEED=63289
ANCHORS=(0,12,23,35)

def tv(a,b):
    if set(a)!=set(b):
        raise ValueError('incompatible legal support')
    return sum(abs(a[k]-b[k]) for k in a)/2

def collision(weights):
    """Probability that two independent samples select different moves."""
    if abs(sum(weights.values())-1)>1e-6 or any(p<0 for p in weights.values()):
        raise ValueError('invalid sampling distribution')
    return max(0.,1.-sum(p*p for p in weights.values()))

def same_history(b):
    c=b.root()
    for m in b.move_stack: c.push(m)
    if c.fen()!=b.fen() or c.move_stack!=b.move_stack:
        raise ValueError('history replay diverged')
    return c

def bootstrap(rows,k):
    blocks=defaultdict(list)
    for r in rows:blocks[r['game']].append(r[k])
    a=np.array([[sum(v),len(v)] for v in blocks.values()],float)
    b=a[np.random.default_rng(SEED).integers(len(a),size=(4000,len(a)))].sum(1)
    return np.quantile(b[:,0]/b[:,1],[.025,.975]).tolist()

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('games','manifest','checkpoint','out'):
        q.add_argument('--'+k,type=Path,required=True)
    q.add_argument('--threads',type=int,default=2)
    a=q.parse_args()
    man=json.loads(a.manifest.read_text())
    if ('reserve' in str(a.games.resolve()).casefold() or
        man['historical_test_pgn_sha256']!=digest(a.games)):
        raise ValueError('refuse unverified or reserve input')
    from research.v6_independent.model import load
    from tal.protocol import game_id
    expected=[g['id'] for g in man['game_provenance']]
    observed=[]
    r=load(a.checkpoint,threads=a.threads,mode='review',style=True,book=True)
    p=copy(r)
    p.mode='practice'  # new object; identical model parameters and new per-instance cache keys
    s=copy(r)
    s.mode='study'
    rows=[]
    with a.games.open(encoding='utf-8') as f:
        while (g:=chess.pgn.read_game(f)) is not None:
            record=identify(g)
            if not record or g.errors or g.headers['Result'] not in RESULTS:
                raise ValueError('expected completed standard Tal game')
            identifier=game_id(record);observed.append(identifier)
            b=g.board(); own=[]
            for m in g.mainline_moves():
                if b.turn==record['tal'] and not b.is_game_over():
                    own.append(b.copy(stack=True))
                b.push(m)
            for i in ANCHORS:
                if i>=len(own):continue
                b=own[i];prev=own[max(0,i-2)]; after=own[min(len(own)-1,i+2)]
                rr=r.choose(b); pw=p.weights(b);rw=r.weights(b)
                for other in (after,prev):
                    r.choose(other);p.weights(other)
                # Revisit from a freshly reconstructed board after other positions.
                again=same_history(b)
                p._neural.cache_clear()
                history_drift=tv(rw,r.weights(again))
                practice_drift=tv(pw,p.weights(again))
                if set(pw)!={m.uci() for m in b.legal_moves}:
                    raise ValueError('practice probabilities outside exact legal support')
                seed=int(hashlib.sha256(f'{SEED}:{identifier}:{i}'.encode()).hexdigest()[:16],16)
                rng=random.Random(seed)
                paired=[(rng.getrandbits(64),rng.getrandbits(64)) for _ in range(32)]
                def samples(policy, w):
                    # Exercise the actual chooser on the original and revisited
                    # board, then simulate the exact categorical mass (no repeated model inference).
                    u=paired[0][0]
                    check=policy.choose(b,random.Random(u))!=policy.choose(again,random.Random(u))
                    keys=list(w); masses=list(w.values())
                    def pick(key):return random.Random(key).choices(keys,weights=masses)[0]
                    disagreement=sum(pick(u)!=pick(v) for u,v in paired)/len(paired)
                    return int(check),disagreement
                sw=s.weights(b)
                s.choose(after,random.Random(seed));s.choose(prev,random.Random(seed))
                stv=tv(sw,s.weights(again))
                same_p,diff_p=samples(p,pw)
                same_s,diff_s=samples(s,sw)
                b0=chess.Board(b.fen()); p_raw=p.raw_probs(b);p_no_history=p.raw_probs(b0)
                rows.append({'game':identifier,'ply':b.ply(),'review_book':r.in_book(b),
                  'practice_book':p.in_book(b),'study_book':s.in_book(b),'review_changed':rr!=r.choose(again),
                  'review_weight_tv':history_drift,'practice_weight_tv':practice_drift,'study_weight_tv':stv,
                  'same_seed_disagreement':same_p,'study_same_seed_disagreement':same_s,
                  'new_seed_disagreement_fraction':diff_p,'study_new_seed_disagreement_fraction':diff_s,
                  'new_seed_disagreement_expected':collision(pw),'study_new_seed_disagreement_expected':collision(sw),
                  'history_removed_raw_tv':tv(p_raw,p_no_history),
                  'history_removed_raw_top1_changed':max(p_raw,key=p_raw.get)!=max(p_no_history,key=p_no_history.get)})
    if observed!=expected: raise ValueError('game membership/order differs from split guard')
    keys=['review_changed','review_weight_tv','practice_weight_tv','same_seed_disagreement','new_seed_disagreement_fraction','new_seed_disagreement_expected','history_removed_raw_tv','history_removed_raw_top1_changed','study_weight_tv','study_same_seed_disagreement','study_new_seed_disagreement_expected','study_new_seed_disagreement_fraction']
    def summarise(rs):
        return {'anchors':len(rs),'games':len({v['game'] for v in rs}),
                'max_review_tv':max(v['review_weight_tv'] for v in rs),'max_practice_tv':max(v['practice_weight_tv'] for v in rs),
                'means':{k:float(np.mean([v[k] for v in rs])) for k in keys},
                'game_bootstrap95':{k:bootstrap(rs,k) for k in keys}}
    cards={name:summarise(rs) for name,rs in (
           ('all',rows),('out_of_practice_book',[v for v in rows if not v['practice_book']]),
           ('out_of_review_book',[v for v in rows if not v['review_book']]),
           ('out_of_study_book',[v for v in rows if not v['study_book']])) if rs}
    report={'source_sha256':digest(a.games),'seed':SEED,'paired_draws_per_anchor':32,
            'anchor_tal_turn_zero_based':ANCHORS,'summary':cards,'rows':rows,
            'limits':['Offline API-rule replica; not a browser or client replay test.',
              'Categorical draws from the exact policy mass estimate sampling variation, not a mistake rate. Same seed plus same full history tests execution repeatability.',
              'Stripping history deliberately changes inputs. This estimates sensitivity, not which move is stronger.']}
    with a.out.open('x') as out: json.dump(report,out,indent=2,allow_nan=False);out.write('\n')
    print(cards['all'],flush=True)

if __name__=='__main__':main()
