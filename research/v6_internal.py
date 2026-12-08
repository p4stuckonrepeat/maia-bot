"""Offline v6 pilot: low-rank adaptation inside configurable final DSC transformer blocks.

Caches frozen prefix activations; trains only low-rank residuals. Native value
head is retained as a control. No server, live-game input or deployment.
"""
import argparse
import json
from pathlib import Path
import random

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

from chessds_dsc.predictor import PositionInput
from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for, distinct

class LoRA(nn.Module):
    def __init__(self, base, rank=4):
        super().__init__()
        self.base=base
        self.a=nn.Linear(base.in_features,rank,bias=False)
        self.b=nn.Linear(rank,base.out_features,bias=False)
        nn.init.zeros_(self.b.weight)
    def forward(self,x):
        return self.base(x)+self.b(self.a(x))

def examples(games):
    for g in games:
        c=side_for(g,g.headers.get("ResearchPlayer","Tal"));b=g.board()
        result=1 if g.headers["Result"]=="1/2-1/2" else (2 if (g.headers["Result"]=="1-0")==bool(c) else 0)
        for move in g.mainline_moves():
            if b.turn==c:
                yield b.copy(stack=True),move.uci(),result
            b.push(move)

def encode_batch(dsc,rows):
    enc=[dsc._encode(PositionInput(b)) for b,_,_ in rows]
    tokens=torch.from_numpy(np.stack([e["tokens"] for e in enc]))
    legal=torch.from_numpy(np.stack([e["legal"] for e in enc])).bool()
    def field(name,dtype):
        return torch.tensor([e[name] for e in enc],dtype=dtype)
    kw=[field("elo_mover",torch.float32),field("elo_opp",torch.float32),*[field(n,torch.int64) for n in ("tc","rsys","venue","hist_count")]]
    y=torch.tensor([dict(e["legal_pairs"])[u] for e,(_,u,_) in zip(enc,rows)])
    w=torch.tensor([v for _,_,v in rows])
    return tokens,legal,kw,y,w

@torch.no_grad()
def cache(dsc,games,batch_size,depth=1):
    net=dsc.model
    items=list(examples(games))
    batches=[]
    for i in range(0,len(items),batch_size):
        tokens,legal,kw,y,w=encode_batch(dsc,items[i:i+batch_size])
        h=net.embed(tokens,net.conditioning(*kw))
        for block in net.blocks[:-depth]:
            h=block(h,net.gab_shared)
        x=h.half().float()
        for block in net.blocks[-depth:]:
            x=block(x,net.gab_shared)
        x=net.ln_f(x)
        p=net.policy(x).float().masked_fill(~legal,float("-inf"))
        v=net.wdl(x).float()
        batches.append((h.half(),legal,y,w,p.half(),v))
        if (i//batch_size)%50==0:
            print(f"cached {i+len(y)}/{len(items)} historical positions",flush=True)
    return batches

def output(net,batch,depth=1):
    h,legal,y,w,refp,refv=batch
    x=h.float()
    for block in net.blocks[-depth:]:
        x=block(x,net.gab_shared)
    x=net.ln_f(x)
    p=net.policy(x).float().masked_fill(~legal,float("-inf"))
    v=net.wdl(x).float()
    return p,v

@torch.no_grad()
def evaluate(net,batches,depth=1):
    n=hits=0; pn=vn=br=0.
    for batch in batches:
        _,_,y,w,_,_=batch
        p,v=output(net,batch,depth)
        n+=len(y);hits+=int((p.argmax(1)==y).sum())
        pn+=float(F.cross_entropy(p,y,reduction="sum"))
        vn+=float(F.cross_entropy(v,w,reduction="sum"))
        br+=float((v.softmax(-1)-F.one_hot(w,3)).square().sum())
    return {"positions":n,"top1":hits/n,"policy_nll":pn/n,"wdl_nll":vn/n,"wdl_brier":br/n}

def snapshot(net):
    return {n:p.detach().clone() for n,p in net.named_parameters() if p.requires_grad}

def restore(net,state):
    with torch.no_grad():
        for n,p in net.named_parameters():
            if n in state:
                p.copy_(state[n])

def fit(net,tr,dv,epochs,weight,seed,depth=1):
    params=[p for p in net.parameters() if p.requires_grad]
    opt=torch.optim.AdamW(params,lr=1e-4,weight_decay=.05)
    rng=random.Random(seed)
    baseline=evaluate(net,dv,depth);best=baseline;state=snapshot(net);chosen=0
    for epoch in range(1,epochs+1):
        ids=list(range(len(tr)));rng.shuffle(ids)
        for i in ids:
            batch=tr[i]
            _,legal,y,w,refp,refv=batch
            p,v=output(net,batch,depth)
            # Distill reference policy on the legal support only; avoid 0 * -inf.
            target=refp.float().softmax(-1)
            logp=p.log_softmax(-1).masked_fill(~legal,0.)
            distill=-(target*logp).sum(-1).mean()
            vdistill=-(refv.softmax(-1)*v.log_softmax(-1)).sum(-1).mean()
            loss=F.cross_entropy(p,y)+.5*distill+weight*F.cross_entropy(v,w)+.5*vdistill
            opt.zero_grad();loss.backward();nn.utils.clip_grad_norm_(params,1.);opt.step()
        score=evaluate(net,dv,depth)
        print(json.dumps({"epoch":epoch,"value_weight":weight,"metrics":score}),flush=True)
        if score["policy_nll"]+.5*score["wdl_nll"]<best["policy_nll"]+.5*best["wdl_nll"]:
            best=score;state=snapshot(net);chosen=epoch
    return state,{"baseline":baseline,"candidate":best,"epoch":chosen}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--epochs",type=int,default=2)
    a.add_argument("--batch",type=int,default=8)
    a.add_argument("--rank",type=int,default=4)
    a.add_argument("--depth",type=int,default=1)
    a.add_argument("--objective",choices=["both","policy","joint"],default="both")
    args=a.parse_args()
    if not (1<=args.epochs<=20 and 1<=args.batch<=16 and 1<=args.rank<=32 and args.depth>=1):
        a.error("invalid pilot budget")
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    if not tr or not dv or overlap([key(g) for g in tr],[key(g) for g in dv]):
        raise ValueError("nonempty disjoint corpora required")
    from server import FrozenPolicy
    dsc=FrozenPolicy(args.assets,2).model;net=dsc.model
    net.requires_grad_(False)
    if args.depth>len(net.blocks):
        raise ValueError('depth exceeds transformer blocks')
    tr_cache=cache(dsc,tr,args.batch,args.depth);dv_cache=cache(dsc,dv,args.batch,args.depth)
    ref=evaluate(net,dv_cache,args.depth)
    torch.manual_seed(83)
    for block in net.blocks[-args.depth:]:
        for name in ("qkv","proj","fc1","fc2"):
            setattr(block,name,LoRA(getattr(block,name),args.rank))
    init=snapshot(net)
    initial=evaluate(net,dv_cache,args.depth)
    if abs(ref["policy_nll"]-initial["policy_nll"])>1e-5:
        raise RuntimeError("zero residual changed reference")
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":ref,"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "trainable_parameters":sum(p.numel() for p in net.parameters() if p.requires_grad),"rank":args.rank,"depth":args.depth,"candidates":{},
            "note":"Development only; FP16 cached prefix activations used identically for all candidates. Foundation/pretraining overlap unknown. No release approval."}
    for name,w in [("policy_distill",0.),("joint_distill",.2)]:
        if args.objective!="both" and not name.startswith(args.objective):
            continue
        restore(net,init)
        state,result=fit(net,tr_cache,dv_cache,args.epochs,w,83,args.depth)
        torch.save({"lora":state,"rank":args.rank,"depth":args.depth,"train_fingerprint":report["train_fingerprint"],"dev_fingerprint":report["dev_fingerprint"]},args.output/(name+".pt"))
        report["candidates"][name]=result
        (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    main()
