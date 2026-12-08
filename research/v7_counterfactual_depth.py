"""Small fit-pool depth-sensitivity audit. Never used to fit or rank models."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random

import torch

from research.v7_causal_candidate import Candidate
from research.v7_counterfactual_features import CounterfactualEngine
from research.v7_counterfactual_benchmark import matched_rows, records, verified_split, write

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("data","cache","output","pairs","stockfish"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--count",type=int,default=32)
    a.add_argument("--nodes",type=int,nargs=2,default=(1000,4000))
    args=a.parse_args()
    torch.set_num_threads(1)
    games=verified_split(args.data)["fit"]
    raw=records(args.data/"fit.jsonl")
    options=[]
    for path in sorted(args.cache.glob("fit-*.pt")):
        i=int(path.stem.split("-")[1])
        d=torch.load(path,map_location="cpu",weights_only=True)
        for r in d["rows"]:
            if r["cf_observations"]:
                options.append((i,r["ply"],r))
    if args.count>len(options):
        raise ValueError("depth test exceeds eligible rows")
    sample=random.Random(741).sample(options,args.count)
    cmp=Counter()
    for_audit=[]
    pairs=Candidate.load(args.pairs)
    with CounterfactualEngine(args.stockfish,tuple(args.nodes)) as coach:
        for i,p,lower in sample:
            higher=matched_rows(games[i],i,{p:raw[i][p]},coach,pairs)[0]
            ls,hs=lower["cf_observations"],higher["cf_observations"]
            if ls.keys()!=hs.keys():raise ValueError("depth audit changed shortlist")
            for m,lo in ls.items():
                hi=hs[m]
                section={"move":lo["uci"],"ply":p,"game":i}
                cmp["choices"]+=1
                for flag,pred in (("bad_exposure",lambda x:x["risk"] and min(x["regret"])>=100),
                                  ("feasible_exposure",lambda x:x["risk"] and max(x["regret"])<=35),
                                  ("quiet_robust_pressure",lambda x:x["quiet"] and x["delay"]>=.10),
                                  ("hard_defense",lambda x:x["worst_agree"] and min(x["gap"])>=50)):
                    x,y=bool(pred(lo)),bool(pred(hi))
                    section[flag]=[x,y]
                    if x or y: cmp[flag+"_any"]+=1
                    if x and y: cmp[flag+"_both"]+=1
                    if x!=y:cmp[flag+"_flip"]+=1
                    if x:cmp[flag+"_low"]+=1
                    if y:cmp[flag+"_high"]+=1
                for_audit.append(section)
    write(args.output,{"positions":len(sample),"games":len({i for i,_,_ in sample}),
        "pairs_of_budgets":[[250,1000],list(args.nodes)],"counts":dict(cmp),
        "engine_sha256":hashlib.sha256(args.stockfish.read_bytes()).hexdigest(),
        "selection":"Uniform deterministic sample from eligible training-pool board decisions; descriptive, not a held-out evaluation.",
        "examples":for_audit})
    print(json.dumps(dict(cmp)),flush=True)
if __name__=="__main__": main()
