"""Retrospective comparison of completed standalone games and historical Tal.

No policy, server, move recommendations, or arbitrary position input.
Rates are matched by phase, check status, and material balance.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import chess
import numpy as np
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, phase, side_for
from research.strategic_pilot import material, king_pressure
from research.v6_historical_calibration import features, coordinated, NAMES

def context(b):
    side=b.turn
    m=material(b,side)-material(b,not side)
    return (phase(b),b.is_check(),"behind" if m<=-2 else "ahead" if m>=2 else "balanced")

def counts(g,player):
    side=side_for(g,player)
    b=g.board();out=defaultdict(lambda:np.zeros((len(NAMES),2),dtype=np.int64))
    for move in g.mainline_moves():
        if b.turn==side:
            pre=material(b,side)-material(b,not side)
            p=king_pressure(b,side);c=coordinated(b,side)
            legal=list(b.legal_moves)
            all_features=np.asarray([features(b,m,pre,p,c) for m in legal])
            opportunity=all_features.max(0)>all_features.min(0)
            out[context(b)][:,0]+=opportunity
            out[context(b)][:,1]+=(all_features[legal.index(move)]*opportunity).astype(np.int64)
        b.push(move)
    return dict(out)

def combine(games):
    out=defaultdict(lambda:np.zeros((len(NAMES),2),dtype=np.int64))
    for g in games:
        for k,v in g.items():
            out[k]+=v
    return dict(out)

def matched_rates(hist,candidate,min_opportunities=10):
    rows={}
    h=combine(hist);c=combine(candidate)
    for i,name in enumerate(NAMES):
        a=b=n=0.
        for key in h.keys() & c.keys():
            nh,sh=h[key][i];nc,sc=c[key][i]
            if min(nh,nc)<min_opportunities:
                continue
            # Standardize historical rate to candidate opportunity mix.
            a+=nc*sh/nh;b+=sc;n+=nc
        rows[name]={"matched_candidate_opportunities":int(n),
            "historical_rate":a/n if n else None,"candidate_rate":b/n if n else None,
            "delta":(b-a)/n if n else None}
    return rows

def compare(hist,candidate,seed=83,reps=400):
    result=matched_rates(hist,candidate)
    rng=random.Random(seed)
    boots=defaultdict(list)
    for _ in range(reps):
        rates=matched_rates(rng.choices(hist,k=len(hist)),rng.choices(candidate,k=len(candidate)))
        for k,r in rates.items():
            if r["delta"] is not None:
                boots[k].append(r["delta"])
    for k,r in result.items():
        vals=boots[k]
        r["bootstrap_95ci"]=np.quantile(vals,[.025,.975]).tolist() if len(vals)>=reps*.8 else None
        r["valid_bootstrap_replicates"]=len(vals)
    return result

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--historical-pgn",type=Path,required=True)
    a.add_argument("--completed-pgn",type=Path,required=True)
    a.add_argument("--player",required=True)
    a.add_argument("--output",type=Path,required=True)
    args=a.parse_args()
    h=list(distinct(read_games(args.historical_pgn)));c=list(distinct(read_games(args.completed_pgn)))
    if len(h)<10 or len(c)<5 or overlap([key(g) for g in h],[key(g) for g in c]):
        raise ValueError("need at least ten historical and five disjoint completed games")
    report={"historical_games":len(h),"completed_games":len(c),
        "historical_fingerprint":fingerprint([key(g) for g in h]),"completed_fingerprint":fingerprint([key(g) for g in c]),
        "rates":compare([counts(g,"Tal") for g in h],[counts(g,args.player) for g in c]),
        "limitations":["Motifs are proxies, not verified sacrifices or intentions.",
        "Matching is coarse; opponent strength, openings, era and game outcome may confound comparisons.",
        "Bootstrap intervals are descriptive, not corrected for multiple comparisons.",
        "A negative delta is not automatically a weakness. Completed-game analysis only."]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x") as f:json.dump(report,f,indent=2,allow_nan=False)
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__=="__main__":
    main()
