"""Whole-game causal memory experiment on completed historical PGNs.

Reuses the v5 planning model, with the entire available game history and
opponent profile. Compare with the 32-ply control under the same split.
"""
import argparse
import json
from pathlib import Path
import torch
from research import plan_multitask as p
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap
from research.autonomous_games import opponent_profile

def full_context(b,side):
    window=max(1,len(b.move_stack))
    tokens,n=p.history_tokens(b,side,window)
    profile=opponent_profile(b,side,window)
    values=torch.tensor([profile[k] for k in p.MOTIFS]+[profile["observations"]/window],dtype=torch.float32)
    return tokens,n,values

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--epochs",type=int,default=3)
    args=a.parse_args()
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "candidates":{},"note":"Whole-game GRU context and trajectory prediction, not demonstrated plan revision. Development data only."}
    short=p.context_for
    for name,fn in [("32_ply",short),("whole_game",full_context)]:
        p.context_for=fn
        train=p.collect(tr,ref,"Tal");dev=p.collect(dv,ref,"Tal")
        for adapt in (False,True):
            label=f"{name}_opponent_{adapt}"
            state,result=p.train(train,dev,(.2,.2),adapt,args.epochs,83)
            report["candidates"][label]=result
            torch.save({"state":state,"adapt_opponent":adapt,"context":name,
                        "train_fingerprint":report["train_fingerprint"],"dev_fingerprint":report["dev_fingerprint"]},args.output/(label+".pt"))
            (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
        del train,dev
    p.context_for=short
if __name__=="__main__":
    main()
