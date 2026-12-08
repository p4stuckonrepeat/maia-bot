"""Offline Tal style preference pilot on completed historical games.

Alternatives are unplayed choices, not proven mistakes. Engine labels are
finite-budget proxies. Historical losses and draws are kept.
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
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked, side_for, phase
from research.strategic_pilot import history, move_features, material, king_pressure, mobility, VALUE

def era(g):
    try:
        year=int(g.headers.get("Date","")[:4])
    except ValueError:
        return 3
    return 0 if 1949<=year<=1962 else 1 if 1963<=year<=1979 else 2 if 1980<=year<=1992 else 3

def concepts(b,m):
    side=b.turn
    before=material(b,side)-material(b,not side)
    p=king_pressure(b,side); d=king_pressure(b,not side); mob=mobility(b,side)
    capture=b.is_capture(m); check=b.gives_check(m)
    was_check=b.is_check()
    b.push(m)
    try:
        pressure=king_pressure(b,side)-p
        defense=d-king_pressure(b,not side)
        # Immediate worst material swing after a legal enemy capture, not a
        # verified sacrifice; forced exchanges can produce the same signal.
        worst=material(b,side)-material(b,not side)
        for reply in b.legal_moves:
            if b.is_capture(reply):
                victim=chess.PAWN if b.is_en_passant(reply) else b.piece_type_at(reply.to_square)
                worst=min(worst,material(b,side)-material(b,not side)-VALUE.get(victim,0))
        king=b.king(not side)
        zone=chess.SquareSet(chess.BB_KING_ATTACKS[king]) if king is not None else chess.SquareSet()
        coordinated=set()
        for square in zone:
            coordinated.update(b.attackers(side,square))
        return [float(capture),float(check),float(not capture and not check),
                max(0,before-worst)/9.,pressure,defense,mobility(b,side)-mob,
                len(coordinated)/8.,float(was_check),float(not capture and not check and pressure>0)]
    finally:
        b.pop()

def engine_labels(engine,b,legal,chosen,order,concept,nodes):
    # Evaluate a small, predetermined candidate set including the historical
    # move, likely alternatives and a high-exposure alternative.
    selected={chosen,*order[:3],max(range(len(legal)),key=lambda i:concept[i][3])}
    out={}
    for i in sorted(selected):
        m=chess.Move.from_uci(legal[i])
        score=engine.analyse(b,chess.engine.Limit(nodes=nodes),root_moves=[m])["score"].pov(b.turn)
        out[i]=score.score(mate_score=10000)
    best=max(out.values())
    return {i:max(0,best-v) for i,v in out.items()}

def collect(games,ref,engine,nodes,stride):
    groups=[]
    for gi,g in enumerate(games):
        side=side_for(g,"Tal");b=g.board();rows=[]
        result=g.headers["Result"]
        outcome="draw" if result=="1/2-1/2" else "win" if (result=="1-0")==bool(side) else "loss"
        for ply,m in enumerate(g.mainline_moves()):
            if b.turn==side:
                ranked_moves,probs=ranked(ref,b)
                legal=sorted(u.uci() for u in b.legal_moves)
                ctx=history(b,side,16)
                c=[concepts(b,chess.Move.from_uci(u)) for u in legal]
                x=torch.tensor([move_features(b,u,ctx)+v for u,v in zip(legal,c)],dtype=torch.float32)
                z=torch.tensor([max(probs.get(u,0.),1e-12) for u in legal]).log()
                y=legal.index(m.uci())
                order=[legal.index(u) for u in ranked_moves]
                labels=engine_labels(engine,b,legal,y,order,c,nodes) if engine and ply>=20 and ply% (2*stride) == (0 if side else 1) else {}
                rows.append((x,z,y,torch.tensor(c),labels,era(g),phase(b),outcome))
            b.push(m)
        if rows:
            groups.append(rows)
        if (gi+1)%16==0:
            print("cached games",gi+1,flush=True)
    return groups

class Style(nn.Module):
    def __init__(self,width,era_enabled):
        super().__init__()
        self.era_enabled=era_enabled
        self.era=nn.Embedding(4,8)
        self.hidden=nn.Sequential(nn.Linear(width+8,48),nn.Tanh())
        self.policy=nn.Linear(48,1,bias=False)
        self.concept=nn.Linear(48,10)
        nn.init.zeros_(self.policy.weight)
    def forward(self,row):
        x,z,_,_,_,era_id,*_=row
        e=self.era(torch.tensor(era_id)) if self.era_enabled else x.new_zeros(8)
        h=self.hidden(torch.cat([x,e.expand(len(x),-1)],dim=-1))
        return z+self.policy(h).squeeze(-1),self.concept(h)

def objective(model,row,mode):
    x,z,y,c,labels,*_=row
    pred,aux=model(row)
    lp=pred.log_softmax(0)
    loss=-lp[y]-.5*(z.softmax(0)*lp).sum()
    if mode!="imitation":
        # Contrast against plausible unplayed alternatives, not universal negatives.
        alternatives=[i for i in z.argsort(descending=True).tolist() if i!=y][:3]
        if alternatives:
            loss+=.25*F.softplus(pred[alternatives]-pred[y]).mean()
        loss+=.1*F.smooth_l1_loss(aux,c)
        # Only penalize increased probability on engine-disfavored high-exposure
        # alternatives; do not relabel Tal's actual move or all sacrifices as bad.
        bad=[i for i,v in labels.items() if i!=y and v>=150 and c[i,3]>=2/9]
        if bad:
            loss+=.2*F.relu(lp[bad]-z.log_softmax(0)[bad]).mean()
    return loss

@torch.no_grad()
def evaluate(model,groups):
    buckets={}
    for group in groups:
        for row in group:
            _,z,y,c,labels,e,phase_name,outcome=row
            p=z if model is None else model(row)[0]
            idx=int(p.argmax()); lp=p.log_softmax(0)
            for name in ("all",phase_name,outcome,f"era_{e}"):
                b=buckets.setdefault(name,{"n":0,"hits":0,"nll":0.,"exposure_targets":0,"exposure_hits":0,"quiet_targets":0,"quiet_hits":0,"engine_sample":0,"bad_exposure":0})
                b["n"]+=1;b["hits"]+=int(idx==y);b["nll"]-=float(lp[y])
                if c[y,3]>=2/9:
                    b["exposure_targets"]+=1;b["exposure_hits"]+=int(idx==y)
                if c[y,9]>0:
                    b["quiet_targets"]+=1;b["quiet_hits"]+=int(idx==y)
                if idx in labels:
                    b["engine_sample"]+=1;b["bad_exposure"]+=int(labels[idx]>=150 and c[idx,3]>=2/9)
    for b in buckets.values():
        b["top1"]=b["hits"]/b["n"];b["nll"]/=b["n"]
    return buckets

def train(tr,dv,mode,epochs):
    torch.manual_seed(83);rng=random.Random(83)
    model=Style(tr[0][0][0].shape[1],mode=="era")
    opt=torch.optim.AdamW(model.parameters(),lr=3e-4,weight_decay=.05)
    best=evaluate(model,dv);state={k:v.detach().clone() for k,v in model.state_dict().items()};selected=0
    for epoch in range(1,epochs+1):
        ids=list(range(len(tr)));rng.shuffle(ids)
        for i in ids:
            opt.zero_grad()
            loss=torch.stack([objective(model,row,mode) for row in tr[i]]).mean()
            loss.backward();nn.utils.clip_grad_norm_(model.parameters(),1.);opt.step()
        candidate=evaluate(model,dv)
        if candidate["all"]["nll"]<best["all"]["nll"]:
            best=candidate;state={k:v.detach().clone() for k,v in model.state_dict().items()};selected=epoch
        print(json.dumps({"mode":mode,"epoch":epoch,"metrics":candidate["all"]}),flush=True)
    return state,{"selected_epoch":selected,"metrics":best}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--stockfish",required=True)
    a.add_argument("--nodes",type=int,default=2000)
    a.add_argument("--stride",type=int,default=8)
    a.add_argument("--epochs",type=int,default=4)
    args=a.parse_args()
    if min(args.nodes,args.stride,args.epochs)<1:
        a.error("positive budgets required")
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    with chess.engine.SimpleEngine.popen_uci(args.stockfish) as e:
        e.configure({"Threads":1,"Hash":64})
        train_groups=collect(tr,ref,e,args.nodes,args.stride);dev_groups=collect(dv,ref,e,args.nodes,args.stride)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":evaluate(None,dev_groups),"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),"candidates":{},
            "limitations":["Concept and exposure labels are proxies, not verified sacrifices or intentions.","Engine comparison uses sampled alternatives and finite budget; rates depend on evaluated coverage.","Development selection only; no proven style authenticity."]}
    for mode in ("imitation","contrastive","era"):
        state,result=train(train_groups,dev_groups,mode,args.epochs)
        report["candidates"][mode]=result
        torch.save({"state":state,"mode":mode,"train_fingerprint":report["train_fingerprint"],"dev_fingerprint":report["dev_fingerprint"]},args.output/(mode+".pt"))
        (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    main()
