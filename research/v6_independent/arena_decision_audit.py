"""Recompute the original sampled choices, then independently compare greedy on those boards."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import numpy as np
from research.v6_independent import arena
from research.v6_independent.tactical import STOCKFISH_SHA

PROBE_PLY=(30,60)
NODES=15000

def select(p,meta):
    with p.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.headers['Result']=='*':continue
            opening=g.headers['Event'].split(': ',1)[1]
            color=g.headers['White']==meta['policy']
            state=arena.State(opening,color,chess.Board(),arena.fixture(opening)[1])
            anchors=set(PROBE_PLY)
            for m in g.mainline_moves():
                b=state.board
                if b.ply()>=len(state.prefix) and b.turn==color:
                    available=[x for x in anchors if b.ply()>=x]
                    if available and len(list(b.legal_moves))>1:
                        for x in available:anchors.remove(x)
                        yield state, m
                    state.observe(m)
                else:b.push(m)
                if not anchors:break

def assess(e,b,m):
    info=e.analyse(b,chess.engine.Limit(nodes=NODES,depth=14),root_moves=[m],game=object())
    score=info['score'].pov(b.turn).score(mate_score=1500)
    return int(np.clip(score,-1500,1500)),bool(info.get('lowerbound') or info.get('upperbound'))

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ('arena','checkpoint','stockfish','out'):q.add_argument('--'+k,type=Path,required=True)
    a=q.parse_args()
    meta,_=arena.verify(a.arena)
    if meta.get('decode_mode','native')!='native' or meta['policy_seed'] is None:
        raise ValueError('original sampled practice required')
    if arena.sha(a.stockfish)!=STOCKFISH_SHA:raise ValueError('Stockfish hash mismatch')
    from research.v6_independent.model import load
    p=load(a.checkpoint,threads=2,mode='practice',strength='master',style=True,book=True)
    frozen=[]
    for state,actual in select(a.arena/'games.pgn',meta):
        b=state.board.copy(stack=True)
        w=p.weights(b);top=min(w,key=lambda u:(-w[u],u)); seed=arena.decision_seed(meta['policy_seed'],state)
        if p.choose(b,random.Random(seed))!=actual.uci():
            raise ValueError('identical configured model does not reproduce original sample')
        frozen.append((state.opening,state.color,b,actual,chess.Move.from_uci(top),w[actual.uci()],w[top]))
    data=[]
    with chess.engine.SimpleEngine.popen_uci(a.stockfish) as e:
        e.configure({'Threads':1,'Hash':16})
        for o,c,b,a1,a2,w1,w2 in frozen:
            if a1!=a2:
                p1,lo=assess(e,b,a1);p2,hi=assess(e,b,a2);delta=p2-p1
                bound=lo or hi
            else:
                delta=0;bound=False
            data.append({'opening':o,'color':'white' if c else 'black','ply':b.ply(),'different':a1!=a2,
                         'greedy_minus_sampled_cp':delta,'bounded':bound,'sampled_probability':w1,'greedy_probability':w2})
    estimates={}
    for name,pool in [('all',data),('different',[r for r in data if r['different']]),
                      ('different_unbounded',[r for r in data if r['different'] and not r['bounded']])]:
        by=defaultdict(list)
        for r in pool:by[r['opening']].append(r['greedy_minus_sampled_cp'])
        vals=[x for v in by.values() for x in v];ci=None
        if len(by)>=4:
            z=np.array([[sum(v),len(v)] for v in by.values()]); rng=np.random.default_rng(411)
            res=z[rng.integers(len(z),size=(3000,len(z)))].sum(1)
            ci=np.quantile(res[:,0]/res[:,1],[.025,.975]).tolist()
        estimates[name]={'positions':len(vals),'opening_clusters':len(by),'greedy_better':sum(v>0 for v in vals),
             'sampled_better':sum(v<0 for v in vals),'mean_cp':float(np.mean(vals)) if vals else None,'cluster_ci95':ci}
    result=dict(pgn_sha256=meta['pgn_sha256'],opponent_nodes=meta['nodes'],anchor_plies=PROBE_PLY,
        nodes=NODES,reconstructed_same_seed_picks=len(frozen),estimates=estimates,rows=data,
        limitations=['Retrospective fixed anchors in completed sampled trajectories only.',
        'Greedy and sampled choices frozen before isolated engine inspection. This does not describe counterfactual full games or historical similarity.',
        'Both scores are bounded search estimates, with cap on mate centipawn scores.'])
    arena.write(a.out,result)
    print(estimates,flush=True)
if __name__=='__main__':main()
