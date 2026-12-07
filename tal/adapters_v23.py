"""Offline frozen-policy adapters for historical Tal imitation.

No browser integration, API changes, or model promotion. Fits a small residual
over Maia move logits and compares a shared adapter to an era-conditioned one.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import torch
from torch import nn
import torch.nn.functional as F
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games, forward, samples
from tal.protocol import partition, fingerprint

def era(game):
    try:
        year = int(game.get("year", "?"))
    except (ValueError, TypeError):
        return 4
    return 0 if year < 1960 else 1 if year <= 1962 else 2 if year <= 1975 else 3

class Adapter(nn.Module):
    def __init__(self, moves, rank=24, conditioned=False):
        super().__init__()
        self.conditioned = conditioned
        self.down = nn.Linear(moves, rank, bias=False)
        self.era = nn.Embedding(5, rank) if conditioned else None
        self.up = nn.Linear(rank, moves, bias=False)
        nn.init.zeros_(self.up.weight)
    def forward(self, logits, legal, era_ids):
        # Normalize legal inputs and never treat masked infinities as features.
        logp = F.log_softmax(logits.masked_fill(~legal, -torch.inf), dim=-1)
        features = torch.where(legal, logp.clamp(min=-12), 0.0)
        z = self.down(features)
        if self.era is not None:
            z = z + self.era(era_ids)
        delta = self.up(torch.tanh(z))
        return (logits + delta).masked_fill(~legal, -torch.inf)

def choose_items(games, limit, seed):
    # Keep whole game sequences, so consecutive decisions can be evaluated.
    order = list(range(len(games)))
    random.Random(seed).shuffle(order)
    out = []
    for gi in order:
        out.extend((gi, ply) for ply in range(len(games[gi]["moves"]))
                   if (ply % 2 == 0) == bool(games[gi]["tal"]))
        if len(out) >= limit:
            break
    return out

@torch.no_grad()
def cache(model, enc, games, items):
    model.eval()
    logits, masks, targets, eras = [], [], [], []
    for start in range(0, len(items), 64):
        batch = items[start:start+64]
        t,m,y,_ = enc.batch(games,batch)
        if len(y) != len(batch):
            raise RuntimeError("Unexpected missing move encoding")
        lm,_ = forward(model,t,m)
        logits.append(torch.where(m,lm,0.0).cpu().half())
        masks.append(m.cpu())
        targets.append(y.cpu())
        eras.extend(era(games[gi]) for gi,_ in batch)
    return torch.cat(logits),torch.cat(masks),torch.cat(targets),torch.tensor(eras)

def triples(items):
    index = {x:i for i,x in enumerate(items)}
    return torch.tensor([[i,index[gi,ply+2],index[gi,ply+4]]
                         for i,(gi,ply) in enumerate(items)
                         if (gi,ply+2) in index and (gi,ply+4) in index], dtype=torch.long).reshape(-1,3)

def rows(data, indices):
    return [x[indices].to(DEVICE) for x in data]

def predict(adapter, z, m, e):
    return z.float().masked_fill(~m,-torch.inf) if adapter is None else adapter(z.float(),m,e)

@torch.no_grad()
def metrics(adapter,data,items):
    if adapter is not None:
        adapter.eval()
    hits, top3, losses = [], [], []
    for ids in torch.arange(len(items)).split(128):
        z,m,y,e=rows(data,ids)
        logits=predict(adapter,z,m,e)
        ranked=logits.topk(3,dim=1).indices
        hits.extend((ranked[:,0]==y).cpu().tolist())
        top3.extend((ranked==y[:,None]).any(1).cpu().tolist())
        losses.extend(F.cross_entropy(logits,y,reduction="none").cpu().tolist())
    h=torch.tensor(hits,dtype=torch.float)
    t=torch.tensor(top3,dtype=torch.float)
    l=torch.tensor(losses)
    groups=defaultdict(list)
    for i,(_,ply) in enumerate(items):
        groups["all"].append(i)
        groups[f"era:{int(data[3][i])}"].append(i)
        if ply>=30:
            groups["post-opening"].append(i)
    result={name:{"n":len(ids),"top1":float(h[ids].mean()),
                  "top3":float(t[ids].mean()),"nll":float(l[ids].mean())}
            for name,ids in groups.items()}
    seq=triples(items)
    if len(seq):
        result["three-consecutive"]={"n":len(seq),"top1":float(h[seq].prod(1).mean()),
                                     "mean_worst_nll":float(l[seq].max(1).values.mean())}
    return result

def fit(train, train_items, val, val_items, conditioned, sequence_weight, epochs):
    torch.manual_seed(41)
    rng=torch.Generator().manual_seed(41)
    adapter=Adapter(train[0].shape[1],conditioned=conditioned).to(DEVICE)
    opt=torch.optim.AdamW(adapter.parameters(),lr=1e-3,weight_decay=0.01)
    seq=triples(train_items)
    if sequence_weight and not len(seq):
        raise RuntimeError("No complete training sequences")
    best_score=float("inf")
    best=None
    for epoch in range(epochs):
        adapter.train()
        for ids in torch.randperm(len(train_items),generator=rng).split(128):
            z,m,y,e=rows(train,ids)
            loss=F.cross_entropy(predict(adapter,z,m,e),y)
            if sequence_weight:
                chosen=seq[torch.randint(len(seq),(24,),generator=rng)].flatten()
                z2,m2,y2,e2=rows(train,chosen)
                nll=F.cross_entropy(predict(adapter,z2,m2,e2),y2,reduction="none").view(-1,3)
                # Penalize the weakest prediction in each historical three-decision sequence.
                loss=loss+sequence_weight*nll.max(1).values.mean()
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(adapter.parameters(),1.0)
            opt.step()
        result=metrics(adapter,val,val_items)
        objective=result["all"]["nll"]
        print(f"epoch {epoch+1}: validation NLL={objective:.4f}, top1={result['all']['top1']:.2%}",flush=True)
        if objective<best_score:
            best_score=objective
            best={k:v.detach().cpu().clone() for k,v in adapter.state_dict().items()}
    adapter.load_state_dict(best)
    return adapter

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--train-positions",type=int,default=8000)
    p.add_argument("--val-positions",type=int,default=2000)
    p.add_argument("--epochs",type=int,default=8)
    a=p.parse_args()
    torch.manual_seed(41)
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    ti=choose_items(train,a.train_positions,41)
    vi=choose_items(val,a.val_positions,43)
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    enc=Encoder(eng)
    tr=cache(eng.model,enc,train,ti)
    va=cache(eng.model,enc,val,vi)
    report={"split":"existing validation/development","split_fingerprint":manifest,
            "train_positions":len(ti),"validation_positions":len(vi),
            "note":"Frozen base Maia output adapter; not internal transformer LoRA. Teacher-forced sequence loss, not autonomous search. Era labels describe historical dates; era choices are not inferred. No independent test or promotion.",
            "models":{"frozen_maia":metrics(None,va,vi)}}
    for name,conditioned,sw in [("shared",False,0.0),("era",True,0.0),("era_sequence",True,0.25)]:
        print("Fitting",name,flush=True)
        model=fit(tr,ti,va,vi,conditioned,sw,a.epochs)
        result=metrics(model,va,vi)
        report["models"][name]=result
        print(name,json.dumps(result),flush=True)
        torch.save({"adapter_state":model.state_dict(),"conditioned":conditioned,
                    "rank":24,"sequence_weight":sw,"split_fingerprint":manifest},f"adapter-{name}.pt")
    Path("tal-v23-adapters.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
