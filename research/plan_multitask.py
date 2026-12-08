"""Offline multitask experiment: causal memory, plan forecasting, opponent context and WDL.

No arbitrary-position service. Uses completed PGNs and a frozen reference.
Future plan targets are training labels only, never inference inputs.
"""
import argparse
import json
from pathlib import Path
import random

import chess
import torch
from torch import nn
import torch.nn.functional as F

from research.strategic_pilot import history, move_features, snapshot, material, king_pressure
from research.autonomous_games import describe_move, opponent_profile
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, ranked, side_for, phase

WINDOW=32
MOTIFS=("capture","check","quiet","pawn_move","pressure_delta","defensive_pressure_reduction")
PLAN_KEYS=("material","pressure","mobility","pawn_moves")
HORIZONS=(5,10,15)

def history_tokens(b,side,window=WINDOW):
    replay=b.copy(stack=True)
    records=[]
    for _ in range(window):
        if not replay.move_stack:
            break
        m=replay.pop()
        f=describe_move(replay,m)
        records.append([float(replay.turn==side),m.from_square/63.,m.to_square/63.,
                        float(bool(m.promotion)),*[f[k] for k in MOTIFS],
                        *snapshot(replay,side)])
    width=4+len(MOTIFS)+len(snapshot(b,side))
    if not records:
        return torch.zeros(1,width),0
    return torch.tensor(list(reversed(records)),dtype=torch.float32),len(records)

def context_for(b,side):
    tokens,n=history_tokens(b,side)
    profile=opponent_profile(b,side)
    profile=torch.tensor([profile[k] for k in MOTIFS]+[profile["observations"]/WINDOW],dtype=torch.float32)
    return tokens,n,profile

def outcome(g,side):
    result=g.headers["Result"]
    return 1 if result=="1/2-1/2" else (0 if (result=="1-0")==bool(side) else 2)

def plans(b,following,side):
    # Targets summarize realized trajectories, not the player's private intentions.
    # No target for an incomplete horizon.
    board=b.copy(stack=True)
    base=snapshot(board,side)
    targets=[]; mask=[]; pawn_moves=0
    for i,m in enumerate(following[:2*max(HORIZONS)]):
        if board.turn==side and board.piece_type_at(m.from_square)==chess.PAWN:
            pawn_moves+=1
        board.push(m)
        if i+1 in [2*h for h in HORIZONS]:
            cur=snapshot(board,side)
            targets.append([cur[0]-base[0],cur[1]-base[1],cur[3]-base[3],pawn_moves/(i+1)])
            mask.append(True)
    while len(targets)<len(HORIZONS):
        targets.append([0.]*len(PLAN_KEYS))
        mask.append(False)
    return torch.tensor(targets,dtype=torch.float32),torch.tensor(mask)

class PlanNet(nn.Module):
    def __init__(self,move_width,token_width,hidden=48,adapt_opponent=True):
        super().__init__()
        self.adapt_opponent=adapt_opponent
        self.project=nn.Linear(token_width,hidden)
        self.memory=nn.GRU(hidden,hidden,batch_first=True)
        self.opponent=nn.Linear(len(MOTIFS)+1,16)
        self.context=nn.Sequential(nn.Linear(hidden+16,hidden),nn.Tanh())
        self.policy=nn.Sequential(nn.Linear(move_width+hidden,hidden),nn.Tanh(),nn.Linear(hidden,1,bias=False))
        self.plan=nn.Linear(hidden,len(HORIZONS)*len(PLAN_KEYS))
        self.value=nn.Sequential(nn.Linear(hidden+move_width,hidden),nn.Tanh(),nn.Linear(hidden,3))
        nn.init.zeros_(self.policy[-1].weight)
        nn.init.zeros_(self.value[-1].weight)
        nn.init.zeros_(self.value[-1].bias)

    def forward(self,row):
        x,z,tokens,n,profile,base_wdl,*_=row
        _,h=self.memory(torch.tanh(self.project(tokens))[None,:,:])
        h=h[-1,0] if n else torch.zeros_like(h[-1,0])
        op=torch.tanh(self.opponent(profile if self.adapt_opponent else torch.zeros_like(profile)))
        c=self.context(torch.cat([h,op]))
        logits=z+self.policy(torch.cat([x,c.expand(len(x),-1)],dim=1)).squeeze(-1)
        # Reference policy-weighted features are independent of historical target.
        pooled=(x*torch.softmax(z,dim=0)[:,None]).sum(0)
        value=base_wdl+self.value(torch.cat([c,pooled]))
        return logits,value,self.plan(c).reshape(len(HORIZONS),len(PLAN_KEYS))

def collect(games,ref,player):
    groups=[]
    for g in games:
        side=side_for(g,player) if player else None
        b=g.board(); moves=list(g.mainline_moves()); rows=[]
        for i,m in enumerate(moves):
            if side is None or b.turn==side:
                s=b.turn
                pred=ref.model.predict(b)
                _,prob=ranked(ref,b,pred)
                legal=sorted(u.uci() for u in b.legal_moves)
                ctx=history(b,s,WINDOW)
                x=torch.tensor([move_features(b,u,ctx) for u in legal],dtype=torch.float32)
                z=torch.tensor([max(prob.get(u,0.),1e-12) for u in legal]).log()
                wdl=torch.tensor([pred.wdl.win,pred.wdl.draw,pred.wdl.loss]).clamp_min(1e-12).log()
                tokens,n,profile=context_for(b,s)
                y,mask=plans(b,moves[i:],s)
                rows.append((x,z,tokens,n,profile,wdl,legal.index(m.uci()),outcome(g,s),y,mask,phase(b),i))
            b.push(m)
        if rows:
            groups.append(rows)
    return groups

def loss_row(model,row,weights):
    logits,value,plan=model(row)
    _,_,_,_,_,_,move,result,y,mask,*_=row
    policy_loss=-F.log_softmax(logits,dim=0)[move]
    value_loss=-F.log_softmax(value,dim=0)[result]
    plan_loss=F.smooth_l1_loss(plan[mask],y[mask]) if mask.any() else plan.sum()*0
    return policy_loss+weights[0]*value_loss+weights[1]*plan_loss

@torch.no_grad()
def evaluate(model,groups):
    totals={"positions":0,"top1":0.,"policy_nll":0.,"wdl_nll":0.,"wdl_brier":0.,"plan_mae":0.,"plan_elements":0}
    for group in groups:
        for row in group:
            _,z,_,_,_,base_wdl,move,result,y,mask,*_=row
            logits,value,plan=(z,base_wdl,torch.zeros_like(y)) if model is None else model(row)
            totals["positions"]+=1
            totals["top1"]+=float(int(logits.argmax())==move)
            totals["policy_nll"]-=float(F.log_softmax(logits,dim=0)[move])
            totals["wdl_nll"]-=float(F.log_softmax(value,dim=0)[result])
            totals["wdl_brier"]+=float((torch.softmax(value,dim=0)-F.one_hot(torch.tensor(result),3)).square().sum())
            totals["plan_mae"]+=float((plan[mask]-y[mask]).abs().sum())
            totals["plan_elements"]+=int(mask.sum())*len(PLAN_KEYS)
    n=totals["positions"]
    if not n:
        raise ValueError("empty evaluation")
    for k in ("top1","policy_nll","wdl_nll","wdl_brier"):
        totals[k]/=n
    totals["plan_mae"]=totals["plan_mae"]/totals["plan_elements"] if totals["plan_elements"] else None
    return totals

def train(groups,dev,weights,opponent,epochs,seed):
    torch.manual_seed(seed)
    rng=random.Random(seed)
    row=groups[0][0]
    net=PlanNet(row[0].shape[1],row[2].shape[1],adapt_opponent=opponent)
    opt=torch.optim.AdamW(net.parameters(),lr=3e-4,weight_decay=.02)
    base=evaluate(None,dev)
    best=evaluate(net,dev)
    state={k:v.detach().clone() for k,v in net.state_dict().items()}
    selected=0
    # Preregistered exploratory selection score, not a production gate.
    def score(m):
        return m["policy_nll"]+.5*m["wdl_nll"]
    for e in range(1,epochs+1):
        ids=list(range(len(groups)));rng.shuffle(ids)
        net.train()
        for i in ids:
            for row in groups[i]:
                opt.zero_grad()
                loss=loss_row(net,row,weights)
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(),1.)
                opt.step()
        net.eval()
        candidate=evaluate(net,dev)
        if score(candidate)<score(best):
            best=candidate
            state={k:v.detach().clone() for k,v in net.state_dict().items()}
            selected=e
    return state,{"reference":base,"candidate":best,"epoch":selected,
                  "better_joint_nll":score(best)<score(base)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--player",default="Tal")
    p.add_argument("--epochs",type=int,default=3)
    p.add_argument("--seed",type=int,default=83)
    a=p.parse_args()
    if a.epochs<1:
        p.error("epochs must be positive")
    tr=list(distinct(read_games(a.train_pgn)));dv=list(distinct(read_games(a.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,2)
    a.output.mkdir(parents=True,exist_ok=False)
    train_groups=collect(tr,ref,a.player)
    dev_groups=collect(dv,ref,a.player)
    report={"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "candidates":{},"note":"Exploratory; no final reserve or autonomous validation. Plans are trajectory proxies."}
    for name,w,op in [("policy_only",(0.,0.),False),("joint_no_opponent",(.5,.2),False),
                       ("joint_opponent",(.5,.2),True),("joint_no_plan",(.5,0.),True)]:
        state,results=train(train_groups,dev_groups,w,op,a.epochs,a.seed)
        report["candidates"][name]=results
        torch.save({"state":state,"adapt_opponent":op,"weights":w,"train_fingerprint":report["train_fingerprint"],"dev_fingerprint":report["dev_fingerprint"]},a.output/(name+".pt"))
        (a.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    main()
