"""Offline independent value calibration against completed-game and engine labels.

This fits a small, separate head; never overwrites the DSC value or style policy.
"""
import argparse
import json
from pathlib import Path
import random
import math
import chess
import chess.engine
import torch
from torch import nn
import torch.nn.functional as F

from research.strategic_pilot import snapshot
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, phase

def collect(games,ref,engine,nodes,stride):
    rows=[]
    for gi,g in enumerate(games):
        b=g.board()
        for i,m in enumerate(g.mainline_moves()):
            if i>=20 and i%stride==0:
                pred=ref.model.predict(b)
                wdl=[float(pred.wdl.win),float(pred.wdl.draw),float(pred.wdl.loss)]
                base=torch.tensor(wdl).clamp_min(1e-8).log()
                x=torch.tensor(snapshot(b,b.turn)+[min(b.fullmove_number,100)/100.]+wdl)
                labels=[]
                for budget in (nodes,4*nodes):
                    result=engine.analyse(b,chess.engine.Limit(nodes=budget))
                    v=result["score"].pov(b.turn).wdl(model="sf",ply=b.ply())
                    labels.append(torch.tensor([v.wins,v.draws,v.losses],dtype=torch.float32)/1000)
                outcome=1 if g.headers["Result"]=="1/2-1/2" else (0 if (g.headers["Result"]=="1-0")==bool(b.turn) else 2)
                rows.append((x,base,labels[0],labels[1],outcome,phase(b),gi))
            b.push(m)
    if not rows:
        raise ValueError("no sampled positions")
    return rows

class Value(nn.Module):
    def __init__(self,width):
        super().__init__()
        self.net=nn.Sequential(nn.Linear(width,32),nn.Tanh(),nn.Linear(32,3))
        nn.init.zeros_(self.net[-1].weight);nn.init.zeros_(self.net[-1].bias)
    def forward(self,x,base):
        return base+self.net(x)

def tensors(rows):
    x,b,l,h=map(torch.stack,zip(*[r[:4] for r in rows]))
    y=torch.tensor([r[4] for r in rows])
    return x,b,l,h,y

@torch.no_grad()
def metrics(model,rows):
    x,b,l,h,y=tensors(rows)
    p=(b if model is None else model(x,b)).softmax(-1)
    return {"positions":len(rows),"engine_brier":float((p-h).square().sum(-1).mean()),
            "engine_nll":float(-(h*p.clamp_min(1e-8).log()).sum(-1).mean()),
            "human_brier":float((p-F.one_hot(y,3)).square().sum(-1).mean()),
            "budget_disagreement":float((l-h).abs().sum(-1).mean())}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--stockfish",required=True)
    a.add_argument("--nodes",type=int,default=2000)
    a.add_argument("--stride",type=int,default=12)
    args=a.parse_args()
    if args.nodes<1 or args.stride<1:
        a.error("positive nodes and stride required")
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    with chess.engine.SimpleEngine.popen_uci(args.stockfish) as e:
        e.configure({"Threads":1,"Hash":64})
        train=collect(tr,ref,e,args.nodes,args.stride);dev=collect(dv,ref,e,args.nodes,args.stride)
    x,b,l,h,y=tensors(train)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":metrics(None,dev),"candidates":{},"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),"nodes":[args.nodes,4*args.nodes],"note":"Engine WDL is an approximate teacher, not ground truth. Development only."}
    for reg in (.5,2.):
        torch.manual_seed(83)
        model=Value(x.shape[1]);opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.05)
        best=metrics(model,dev);state={k:v.detach().clone() for k,v in model.state_dict().items()};epoch=0
        # Downweight disagreement between independent search budgets.
        confidence=1/(1+(l-h).abs().sum(-1))
        for i in range(20):
            z=model(x,b).log_softmax(-1)
            loss=(-(h*z).sum(-1)*confidence).mean()-reg*(b.softmax(-1)*z).sum(-1).mean()
            opt.zero_grad();loss.backward();opt.step()
            result=metrics(model,dev)
            if result["engine_brier"]<best["engine_brier"]:
                best=result;state={k:v.detach().clone() for k,v in model.state_dict().items()};epoch=i+1
        report["candidates"][str(reg)]={"metrics":best,"epoch":epoch}
        torch.save({"state":state,"width":x.shape[1]},args.output/f"value-{reg}.pt")
    (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
