"""Bounded standalone self-play policy-gradient pilot with historical style anchor."""
import argparse
import json
from pathlib import Path
import random

import chess
import torch
import torch.nn.functional as F

from research.strategic_pilot import Residual, history, move_features, cache, metrics, scores
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked
from research.autonomous_games import Reference, style_scores, choose, terminal

def features(ref,b):
    _,p=ranked(ref,b)
    legal=sorted(m.uci() for m in b.legal_moves)
    ctx=history(b,b.turn,32)
    x=torch.tensor([move_features(b,u,ctx) for u in legal],dtype=torch.float32)
    z=torch.tensor([max(p.get(u,0.),1e-12) for u in legal]).log()
    return legal,x,z

def generate(ref,model,side,style,seed,cap):
    rng=random.Random(seed)
    b=chess.Board();rows=[]
    opponent=Reference(ref)
    with torch.no_grad():
        while not terminal(b) and len(b.move_stack)<cap:
            if b.turn==side:
                legal,x,z=features(ref,b)
                logits=model(x,z)
                u=choose(dict(zip(legal,logits.tolist())),rng,1.)
                rows.append((x,z,legal.index(u)))
            else:
                u=choose(style_scores(opponent,b,style),rng,.8)
            m=chess.Move.from_uci(u)
            if m not in b.legal_moves:
                raise RuntimeError("illegal generated move")
            b.push(m)
    result=terminal(b)
    reward=None if result is None else 0. if result.winner is None else 1. if result.winner==side else -1.
    return rows,{"seed":seed,"style":style,"color":"white" if side else "black",
                 "result":result.result() if result else "*","reward":reward,"plies":len(b.move_stack)}

def update(model,opt,rows,reward,historical,rng):
    if reward is None or not rows:
        return
    policy=[];distill=[]
    for x,z,y in rows:
        logp=F.log_softmax(model(x,z),dim=0)
        policy.append(-reward*logp[y])
        distill.append(-(z.softmax(0)*logp).sum())
    anchor,*_=scores(model,historical[rng.randrange(len(historical))],.1)
    loss=torch.stack(policy).mean()+.5*torch.stack(distill).mean()+anchor
    opt.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--games",type=int,default=8)
    a.add_argument("--max-plies",type=int,default=240)
    args=a.parse_args()
    if not 2<=args.games<=32 or not 20<=args.max_plies<=512:
        a.error("invalid pilot budget")
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    tg=cache(tr,ref,"Tal",32);dg=cache(dv,ref,"Tal",32)
    torch.manual_seed(83);rng=random.Random(83)
    model=Residual(tg[0][0][0].shape[1]);opt=torch.optim.AdamW(model.parameters(),lr=1e-4,weight_decay=.05)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":metrics(None,dg),"games":[],"completed_updates":0,
            "train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "note":"Exploratory policy-gradient pilot, not strong self-play evidence. Unfinished games do not produce reward. Training game results are not independent validation."}
    for i in range(args.games):
        style=("reference","aggressive","positional","defensive")[(i//2)%4]
        rows,g=generate(ref,model,bool(i%2),style,830+i,args.max_plies)
        if g["reward"] is not None:
            update(model,opt,rows,g["reward"],tg,rng)
            report["completed_updates"]+=1
        report["games"].append(g)
        report["candidate"]=metrics(model,dg)
        (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
        torch.save({"state":model.state_dict(),"window":32,"train_fingerprint":report["train_fingerprint"],
                    "dev_fingerprint":report["dev_fingerprint"]},args.output/"selfplay.pt")
        print(json.dumps(g),flush=True)
if __name__=="__main__":
    main()
