"""Offline historical sequence imitation; no deployment or live-game integration."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import chess
import torch
from torch import nn
import torch.nn.functional as F
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games
from tal.protocol import partition, fingerprint
from tal.adapters_v23 import cache, choose_items, rows, triples
from tal.paired_audit_v23 import paired_interval
from tal.imitate import build_book, key

class HistoryAdapter(nn.Module):
    """Residual policy model with causal recurrent context; reset for every game."""
    def __init__(self, moves, hidden=48):
        super().__init__()
        self.moves=moves
        self.project=nn.Linear(moves,hidden,bias=False)
        self.previous=nn.Embedding(moves+1,hidden)
        self.recurrent=nn.GRU(hidden,hidden,batch_first=True)
        self.output=nn.Linear(hidden,moves,bias=False)
        nn.init.zeros_(self.output.weight)

    def forward(self,z,m,y):
        logp=F.log_softmax(z.masked_fill(~m,-torch.inf),dim=-1)
        features=torch.where(m,logp.clamp(min=-12),0.0)
        # Only the preceding historical move, never the current/future target.
        past=torch.cat([y.new_full((1,),self.moves),y[:-1]])
        x=torch.tanh(self.project(features)+self.previous(past))
        context,_=self.recurrent(x.unsqueeze(0))
        return (z+self.output(context.squeeze(0))).masked_fill(~m,-torch.inf)

def game_groups(items):
    groups=defaultdict(list)
    for i,(g,ply) in enumerate(items):
        groups[g].append(i)
    for group in groups.values():
        ps=[items[i][1] for i in group]
        if ps != list(range(ps[0],ps[0]+2*len(ps),2)) or ps[0]>1:
            raise ValueError("Expected complete chronological game prefix")
    return list(groups.values())

def post_opening_out_of_book(games,items,book):
    available=set(items)
    allowed=set()
    for gi in sorted({i for i,_ in items}):
        g=games[gi]
        board=chess.Board()
        for ply,u in enumerate(g["moves"]):
            if (gi,ply) in available and ply>=30:
                side="white" if board.turn else "black"
                if not book[side].get(key(board)):
                    allowed.add((gi,ply))
            board.push_uci(u)
    return torch.tensor([x in allowed for x in items],dtype=torch.bool)

def sequence_loss(logits,y,eligible):
    # Smooth joint-success surrogate over adjacent historical decisions.
    # CE remains the main objective; the auxiliary term rewards all three
    # targets ranking above their strongest alternatives.
    if len(y)<3:
        return logits.new_zeros(())
    actual=logits.gather(1,y[:,None]).squeeze(1)
    alternatives=logits.scatter(1,y[:,None],-torch.inf).max(1).values
    margin=(actual-alternatives).clamp(-12,12)
    confidence=torch.sigmoid(margin)
    ok=eligible[:-2]&eligible[1:-1]&eligible[2:]
    if not ok.any():
        return logits.new_zeros(())
    joint=confidence[:-2]*confidence[1:-1]*confidence[2:]
    return (1-joint[ok]).mean()

@torch.no_grad()
def evaluate(model,data,items,eligible):
    if model is not None:
        model.eval()
    h=torch.zeros(len(items))
    loss=torch.zeros(len(items))
    for group in game_groups(items):
        ids=torch.tensor(group)
        z,m,y,_=rows(data,ids)
        logits=z.float().masked_fill(~m,-torch.inf) if model is None else model(z.float(),m,y)
        h[ids]=(logits.argmax(1)==y).float().cpu()
        loss[ids]=F.cross_entropy(logits,y,reduction="none").cpu()
    seq=triples(items)
    strict=seq[eligible[seq].all(1)]
    if not len(strict):
        raise RuntimeError("No post-opening out-of-book triples")
    return {"all_top1":float(h.mean()),"nll":float(loss.mean()),
            "all_triples":float(h[seq].prod(1).mean()),
            "strict_top1":float(h[eligible].mean()),
            "strict_triples":float(h[strict].prod(1).mean()),
            "strict_positions":int(eligible.sum()),"strict_sequences":len(strict)},h,strict

def fit(train,ti,te,val,vi,ve,weight,epochs):
    torch.manual_seed(83)
    rng=random.Random(83)
    model=HistoryAdapter(train[0].shape[1]).to(DEVICE)
    opt=torch.optim.AdamW(model.parameters(),lr=3e-4,weight_decay=.02)
    groups=game_groups(ti)
    # Include the unmodified reference as a possible best checkpoint.
    initial,_,_=evaluate(model,val,vi,ve)
    best_metric=(initial["strict_triples"],-initial["nll"])
    best={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
    selected=0
    for epoch in range(epochs):
        model.train()
        rng.shuffle(groups)
        for group in groups:
            ids=torch.tensor(group)
            z,m,y,_=rows(train,ids)
            logits=model(z.float(),m,y)
            loss=F.cross_entropy(logits,y)+weight*sequence_loss(logits,y,te[ids].to(DEVICE))
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),1.0)
            opt.step()
        metric,_,_=evaluate(model,val,vi,ve)
        print(f"epoch {epoch+1} {json.dumps(metric)}",flush=True)
        rank=(metric["strict_triples"],-metric["nll"])
        if rank>best_metric:
            best_metric=rank
            best={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
            selected=epoch+1
    model.load_state_dict(best)
    return model,selected

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reference",required=True)
    p.add_argument("--train-positions",type=int,default=12000)
    p.add_argument("--val-positions",type=int,default=3000)
    p.add_argument("--epochs",type=int,default=5)
    a=p.parse_args()
    torch.set_num_threads(2)
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    ti=choose_items(train,a.train_positions,83)
    vi=choose_items(val,a.val_positions,89)
    book=build_book(train)
    te=post_opening_out_of_book(train,ti,book)
    ve=post_opening_out_of_book(val,vi,book)
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    ck=torch.load(a.reference,map_location=DEVICE,weights_only=True)
    if ck["info"].get("split_fingerprint")!=manifest:
        raise RuntimeError("Reference archive mismatch")
    eng.model.load_state_dict(ck["model_state_dict"])
    enc=Encoder(eng)
    tr=cache(eng.model,enc,train,ti)
    va=cache(eng.model,enc,val,vi)
    ref,h0,strict=evaluate(None,va,vi,ve)
    report={"split":"existing validation/development","split_fingerprint":manifest,
            "note":"Teacher-forced, historical decisions only. Strict triples start after 15 full moves and every position is absent from the train-only opening book. Model selection on validation means intervals are exploratory; not an independent test.",
            "train_positions":len(ti),"validation_positions":len(vi),"reference":ref,"candidates":{}}
    print("reference",json.dumps(ref),flush=True)
    for name,w in [("causal_history",0.0),("causal_history_sequence",0.5)]:
        print("training",name,flush=True)
        model,selected=fit(tr,ti,te,va,vi,ve,w,a.epochs)
        score,h,_=evaluate(model,va,vi,ve)
        interval=paired_interval([vi[s[0]][0] for s in strict.tolist()],
                                 h[strict].prod(1).tolist(),h0[strict].prod(1).tolist())
        score.update({"selected_epoch":selected,"strict_triple_delta":interval})
        report["candidates"][name]=score
        print(name,json.dumps(score),flush=True)
        torch.save({"state":model.state_dict(),"sequence_weight":w,
                    "split_fingerprint":manifest,"selected_epoch":selected},name+".pt")
    Path("tal-v24-history-report.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
