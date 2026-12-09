"""Offline frozen-representation probe for exact near-term tactical threats.

Completed standalone trajectories only. No move recommendations, checkpoints,
runtime selector, or engine evaluation is used or exported by this probe.
"""
from __future__ import annotations
import argparse
from collections import Counter, deque
import hashlib
import json
from pathlib import Path
import math

import chess
import chess.pgn
import torch
from research.v6_independent import arena, model

VALUES={1:1,2:3,3:3,4:5,5:9,6:0}

def immediate_mate(b):
    for m in list(b.legal_moves):
        if not b.gives_check(m):
            continue
        b.push(m)
        try:
            if b.is_checkmate():return True
        finally:b.pop()
    return False

def mate_horizon(b):
    """0=no forced mate within two attacker turns, 1=immediate, 2=within two.
    Includes quiet threats and all legal defenses. Defender draw claims
    disqualify a certificate. No claim is made about longer horizons.
    """
    if b.is_game_over(claim_draw=False):return 0
    if immediate_mate(b):return 1
    for m in sorted(b.legal_moves,key=lambda m:(not b.gives_check(m),m.uci())):
        b.push(m)
        try:
            if b.is_game_over(claim_draw=True):continue
            replies=list(b.legal_moves)
            all_mate=True
            for reply in replies:
                b.push(reply)
                try:
                    if b.is_game_over(claim_draw=False) or not immediate_mate(b):
                        all_mate=False;break
                finally:b.pop()
            if replies and all_mate:return 2
        finally:b.pop()
    return 0

def sample_game(g,side):
    b=g.board();rows=[]
    for m in g.mainline_moves():
        is_tal=b.turn==side and b.ply()>=24
        b.push(m)
        if is_tal and not b.is_game_over(claim_draw=True):
            rows.append(b.copy(stack=True))
    # Predeclared enrichment near game termination, plus dispersed earlier
    # positions; independent of oracle labels and network outputs.
    tail=rows[-12:]
    early=rows[:-12] if len(rows)>12 else []
    if len(early)>8:
        early=[early[round(i*(len(early)-1)/7)] for i in range(8)]
    return early+tail

def positions(inputs):
    seen=set()
    for path in inputs:
        meta,records=arena.verify(path)
        if (meta["checkpoint_sha256"]!=model.SHA or meta["policy"]!="native-deterministic"
            or meta["nodes"] not in (600,2400,9600)
            or meta["decode_mode"]!="argmax_practice_weights"):
            raise ValueError("unexpected frozen arena source")
        with (path/"games.pgn").open() as f:
            while g:=chess.pgn.read_game(f):
                if g.headers["Result"]=="*":continue
                opening=g.headers["Event"].split(": ",1)[1]
                side=g.headers["White"]==meta["policy"]
                gid=hashlib.sha256(" ".join(m.uci() for m in g.mainline_moves()).encode()).hexdigest()
                if gid in seen:continue
                seen.add(gid)
                for b in sample_game(g,side):
                    yield opening,gid,b,meta["nodes"]

def board_features(b,wdl):
    balance=sum(VALUES[p.piece_type]*(1 if p.color==b.turn else -1)
                for p in b.piece_map().values())
    pieces=sum(p.piece_type!=chess.PAWN and p.piece_type!=chess.KING for p in b.piece_map().values())
    king=b.king(not b.turn)
    pressure=sum(bool(b.attackers_mask(b.turn,s)) for s in chess.scan_forward(chess.BB_KING_ATTACKS[king]))
    return torch.tensor([balance/10,pieces/14,pressure/8,float(b.is_check()),
                         b.legal_moves.count()/50,*wdl],dtype=torch.float64)

@torch.inference_mode()
def encode(policy,b):
    from maia3.dataset import tokenize_board,get_historical_tokens
    hist=deque([tokenize_board(b.root())],maxlen=policy.cfg.history)
    root=b.root()
    for m in b.move_stack:
        root.push(m);hist.append(tokenize_board(root))
    tokens=get_historical_tokens(hist,policy.cfg,0.,0.,0.,0.).unsqueeze(0)
    capture=[]
    hook=policy.net.last_ln.register_forward_hook(lambda module,args,out:capture.append(out.detach().clone()))
    try:
        # Fixed 2600/2600 child-side conditioning: the ordinary wrapper
        # clamps opponent conditioning to 2600. No rating inference.
        _,v,_=policy.net(tokens,torch.tensor([2600]),torch.tensor([2600]))
    finally:hook.remove()
    if len(capture)!=1:raise ValueError("representation capture failed")
    p=v[0].softmax(0).tolist()
    h=capture[0][0].to(torch.float64)
    if not torch.isfinite(h).all():raise ValueError("invalid representation")
    return board_features(b,p),h

def fit_predict(train,test,representation):
    x=lambda r:torch.cat((r["base"],r["hidden"])) if representation else r["base"]
    X=torch.stack([x(r) for r in train]);T=torch.stack([x(r) for r in test])
    y=torch.tensor([r["label"]>0 for r in train],dtype=torch.float64)
    if int(y.sum())<8 or int((1-y).sum())<20:return None
    mu=X.mean(0);sd=X.std(0,unbiased=False).clamp_min(.05)
    X=((X-mu)/sd).clamp(-8,8);T=((T-mu)/sd).clamp(-8,8)
    # Fixed regularization and balanced BCE. No threshold fitting or
    # held-out-driven hyperparameter selection.
    w=torch.zeros(X.shape[1],dtype=torch.float64,requires_grad=True)
    c=torch.zeros((),dtype=torch.float64,requires_grad=True)
    weight=torch.where(y>0,.5/y.sum(),.5/(1-y).sum())
    opt=torch.optim.LBFGS([w,c],max_iter=50,line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        loss=(torch.nn.functional.binary_cross_entropy_with_logits(X@w+c,y,reduction="none")*weight).sum()+.10*w.square().sum()
        loss.backward();return loss
    opt.step(closure)
    return (T@w+c).detach().tolist()

def metrics(scores,labels):
    pos=sum(labels);neg=len(labels)-pos
    if not pos or not neg:return {"positions":len(labels),"positives":pos,"auroc":None,"average_precision":None}
    pairs=0.
    for s,y in zip(scores,labels):
        if y:
            pairs+=sum(float(s>t)+.5*float(s==t) for t,z in zip(scores,labels) if not z)
    groups={}
    for s,y in zip(scores,labels):
        a,b=groups.get(s,(0,0));groups[s]=(a+y,b+1)
    tp=n=0;ap=0.
    for s in sorted(groups,reverse=True):
        a,b=groups[s];tp+=a;n+=b;ap+=a/pos*tp/n
    return {"positions":len(labels),"positives":pos,"auroc":pairs/(pos*neg),"average_precision":ap}

def cross_validate(rows):
    results=[];pooled={"base":[],"representation":[]};labels=[]
    for opening in sorted({r["opening"] for r in rows}):
        tr=[r for r in rows if r["opening"]!=opening]
        te=[r for r in rows if r["opening"]==opening]
        y=[int(r["label"]>0) for r in te]
        a=fit_predict(tr,te,False);b=fit_predict(tr,te,True)
        item={"opening":opening,"fit_positions":len(tr),"fit_positives":sum(r["label"]>0 for r in tr),
              "test_positions":len(te),"test_positives":sum(y)}
        if a is None or b is None:
            item["status"]="insufficient_fit_support"
        else:
            item["status"]="scored";item["base"]=metrics(a,y);item["representation"]=metrics(b,y)
            pooled["base"].extend(a);pooled["representation"].extend(b);labels.extend(y)
        results.append(item)
    return {"folds":results,"pooled":{k:metrics(v,labels) for k,v in pooled.items()},
            "support_gate":len(results)>=6 and all(r["status"]=="scored" for r in results)
                          and sum(labels)>=30 and len(labels)-sum(labels)>=100,
            "note":"Pooled scores are descriptive across cross-fitted, differently trained balanced classifiers; not calibrated probabilities."}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("--arena",type=Path,required=True,action="append")
    q.add_argument("--checkpoint",type=Path,required=True)
    q.add_argument("--out",type=Path,required=True)
    a=q.parse_args()
    if len(a.arena)!=3 or any("reserve" in str(p).casefold() for p in a.arena):
        q.error("three frozen nonreserve standalone arenas required")
    policy=model.load(a.checkpoint,threads=2,mode="practice",style=False,book=True)
    rows=[];seen=set()
    for opening,gid,b,nodes in positions(a.arena):
        # Deduplicate exact legal board state across trajectories; if shared
        # across opening groups, keep only the first fixed input occurrence.
        key=" ".join(b.fen().split()[:4])
        if key in seen:continue
        seen.add(key)
        label=mate_horizon(b);base,hidden=encode(policy,b)
        rows.append(dict(opening=opening,game=gid,nodes=nodes,label=label,base=base,hidden=hidden))
        if len(rows)%50==0:print("audited",len(rows),"near mates",sum(r["label"]>0 for r in rows),flush=True)
    if not rows:raise ValueError("empty audit")
    report={"scope":"offline tactical representation probe, not a new playing policy",
            "positions":len(rows),"games":len({r["game"] for r in rows}),
            "label_counts":dict(Counter(r["label"] for r in rows)),
            "checkpoint_sha256":model.SHA,"readout":cross_validate(rows),
            "limitations":["Exact forced mate in <=2 attacker turns only; other tactical motifs not labeled.",
                           "Boards follow recorded Tal moves; an opponent mating opportunity is not necessarily avoidable.",
                           "Near-end enrichment means class prevalence is not a game-wide blunder rate.",
                           "Six opening-family folds, all from previously exposed standalone matches, not a final sealed test.",
                           "No probe weights, per-board scores, recommended moves or runtime policy exported."]}
    arena.write(a.out,report)
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":main()
