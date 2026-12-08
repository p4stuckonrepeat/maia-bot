"""Historical-game style discriminator pilot, not a proof of player identity.

Uses post-opening move features only, no names/years/results as model inputs.
Matching on observed metadata reduces confounding but does not eliminate it.
"""
import argparse
import json
from pathlib import Path
import random
import math
import chess
import torch
from torch import nn
import torch.nn.functional as F
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, side_for, phase
from research.v6_transfer import get_games
from research.v6_style import concepts, era

def vector(g,name):
    side=side_for(g,name);b=g.board();rows=[]
    for move in g.mainline_moves():
        if b.turn==side and b.fullmove_number>15:
            rows.append(concepts(b,move))
        b.push(move)
    if len(rows)<5:
        return None
    t=torch.tensor(rows)
    return torch.cat([t.mean(0),t.std(0,unbiased=False)])

def match_key(g):
    # Broad opening family and year bin; unknown values are not silently imputed.
    eco=g.headers.get("ECO","")
    return (era(g),eco[0] if eco and eco[0] in "ABCDE" else "?")

def rating(g,name):
    side=side_for(g,name)
    try:
        return int(g.headers["WhiteElo" if side else "BlackElo"])
    except (ValueError,KeyError):
        return None

def matched(tal,controls):
    available=list(controls);pairs=[]
    for g in tal:
        x=vector(g,"Tal")
        if x is None:
            continue
        a=rating(g,"Tal")
        for i,(h,name,v) in enumerate(available):
            if match_key(g)!=match_key(h):
                continue
            b=rating(h,name)
            if a is not None and b is not None and abs(a-b)>150:
                continue
            pairs.append((x,v,a is not None and b is not None,match_key(g)))
            available.pop(i)
            break
    return pairs

def tensors(pairs):
    x=torch.stack([v for a,b,*_ in pairs for v in (a,b)])
    y=torch.tensor([v for _ in pairs for v in (1,0)],dtype=torch.float32)
    return x,y

@torch.no_grad()
def metrics(model,pairs):
    x,y=tensors(pairs);p=model(x).squeeze(-1).sigmoid()
    pos=p[y==1];neg=p[y==0]
    cmp=pos[:,None]-neg[None,:]
    auc=float((cmp.gt(0).float()+.5*cmp.eq(0).float()).mean())
    return {"pairs":len(pairs),"balanced_accuracy":float(((p>=.5)==y.bool()).float().mean()),
            "auc":auc,"rating_known_pairs":sum(int(t[2]) for t in pairs),
            "unknown_opening_pairs":sum(t[3][1]=="?" for t in pairs),"unknown_era_pairs":sum(t[3][0]==3 for t in pairs)}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--per-player",type=int,default=64)
    args=a.parse_args()
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("overlap")
    excluded=[key(g) for g in tr+dv]
    controls=[];sources={}
    # Contemporary controls; Alekhine is not a suitable matched-era negative.
    for name in ("Bronstein","Shirov","Kasparov","Karpov","Petrosian"):
        try:
            games,meta=get_games(name,excluded,args.per_player)
        except Exception as e:
            sources[name]={"error":str(e)};continue
        sources[name]=meta
        for g in games:
            x=vector(g,name)
            if x is not None:
                controls.append((g,name,x))
    rng=random.Random(83);rng.shuffle(controls)
    n=int(.8*len(controls))
    train=matched(tr,controls[:n]);dev=matched(dv,controls[n:])
    args.output.mkdir(parents=True,exist_ok=False)
    report={"sources":sources,"train_pairs":len(train),"dev_pairs":len(dev),
            "limitations":["Game-level split; broad era/opening matching, rating matched only where known.","Missing metadata, opponent strength and opening effects can confound identity.","Development results only; no human blind study or generated-game validation yet."]}
    if len(train)<12 or len(dev)<5:
        report["status"]="insufficient matched pairs"
    else:
        torch.manual_seed(83)
        x,y=tensors(train)
        model=nn.Sequential(nn.Linear(x.shape[1],16),nn.Tanh(),nn.Linear(16,1))
        opt=torch.optim.AdamW(model.parameters(),lr=.01,weight_decay=.1)
        for _ in range(40):
            loss=F.binary_cross_entropy_with_logits(model(x).squeeze(-1),y)
            opt.zero_grad();loss.backward();opt.step()
        report.update(status="trained",train=metrics(model,train),development=metrics(model,dev))
        torch.save({"state":model.state_dict(),"width":x.shape[1]},args.output/"discriminator.pt")
    (args.output/"development.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
