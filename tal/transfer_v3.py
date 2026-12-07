"""Offline experiment: low-rank internal adaptation plus player identity.
Related-player transfer uses only archive games screened against Tal held-out games.
Fixed Elo conditioning is NOT evidence of disentanglement.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

import torch
from torch import nn
from torch.nn.utils import parametrize
import torch.nn.functional as F
from maia3.uci import Maia3UCIEngine,parse_args
from tal.train import DEVICE,Encoder,download_games,tal_games,samples,forward
from tal.protocol import partition,fingerprint
from tal.corpus_v3 import download,read_archive,signature,PLAYERS
from tal.adapters_v23 import choose_items,triples
from tal.history_v24 import post_opening_out_of_book
from tal.imitate import build_book

class LowRank(nn.Module):
    def __init__(self,w,rank=4):
        super().__init__()
        self.a=nn.Parameter(torch.randn(rank,w.shape[1],device=w.device,dtype=w.dtype)*0.01)
        self.b=nn.Parameter(torch.zeros(w.shape[0],rank,device=w.device,dtype=w.dtype))
    def forward(self,w):
        return w+self.b@self.a

class PlayerResidual(nn.Module):
    def __init__(self,n_players,moves,rank=16):
        super().__init__()
        self.identity=nn.Embedding(n_players,rank)
        self.output=nn.Linear(rank,moves,bias=False)
        nn.init.zeros_(self.output.weight)
    def forward(self,z,m,player):
        return (z+self.output(self.identity(player))).masked_fill(~m,-torch.inf)

def add_internal(model):
    model.requires_grad_(False)
    layers=model.transformer.layers
    count=0
    for layer in layers[-2:]:
        for module in list(layer.modules()):
            if isinstance(module,nn.Linear) and module.weight.ndim==2:
                parametrize.register_parametrization(module,"weight",LowRank(module.weight))
                count+=1
    if not count: raise RuntimeError("No compatible transformer linear modules")
    return count

def sample_games(games,n,seed):
    pool=samples(games)
    return random.Random(seed).sample(pool,min(n,len(pool)))

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reference",required=True)
    p.add_argument("--per-related",type=int,default=1200)
    p.add_argument("--tal-positions",type=int,default=2400)
    a=p.parse_args()
    torch.manual_seed(119)
    torch.set_num_threads(2)
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    # Exclude exact Tal held-out games even if sourced through another player.
    excluded={signature(g["moves"]) for g in val+test}
    mixed=[{**g,"identity":0} for g in train]
    training_items=sample_games(mixed,a.tal_positions,121)
    counts={"Tal":len(training_items)}
    for ident,player in enumerate(PLAYERS,1):
        try:
            raw,_=download(player)
            games,_=read_archive(raw,player,excluded)
        except Exception as exc:
            print(player,"unavailable",exc,flush=True);continue
        if not games: continue
        start=len(mixed)
        mixed.extend({**g,"identity":ident} for g in games)
        excluded.update(signature(g["moves"]) for g in games)
        new=[(start+gi,ply) for gi,ply in sample_games(games,a.per_related,121+ident)]
        training_items.extend(new);counts[player]=len(new)
    if len(counts)<2: raise RuntimeError("No related-player data")
    vi=choose_items(val,2000,89)
    strict=post_opening_out_of_book(val,vi,build_book(train))
    seq=triples(vi); strict_seq=seq[strict[seq].all(1)]
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    ck=torch.load(a.reference,map_location=DEVICE,weights_only=True)
    if ck["info"].get("split_fingerprint")!=manifest: raise RuntimeError("Split mismatch")
    model=eng.model
    model.load_state_dict(ck["model_state_dict"])
    enc=Encoder(eng)
    t,m,y,_=enc.batch(val,vi[:2])
    if len(y)!=2: raise RuntimeError("Missing validation encoding")
    with torch.no_grad(): z,_=forward(model,t,m)
    style=PlayerResidual(1+len(PLAYERS),z.shape[1]).to(DEVICE)
    def eval_model(use_style):
        model.eval();style.eval()
        hits=[];nll=[]
        with torch.no_grad():
            for i in range(0,len(vi),64):
                t,m,y,_=enc.batch(val,vi[i:i+64])
                if len(y)!=len(vi[i:i+64]):raise RuntimeError("Validation encoding mismatch")
                z,_=forward(model,t,m)
                if use_style: z=style(z,m,torch.zeros(len(y),dtype=torch.long,device=DEVICE))
                hits.extend((z.argmax(1)==y).float().cpu().tolist())
                nll.extend(F.cross_entropy(z,y,reduction="none").cpu().tolist())
        h=torch.tensor(hits)
        return {"top1":float(h.mean()),"nll":sum(nll)/len(nll),
                "three_consecutive":float(h[seq].prod(1).mean()),
                "strict_three_consecutive":float(h[strict_seq].prod(1).mean())}
    reference=eval_model(False)
    modules=add_internal(model)
    parameters=[p for p in model.parameters() if p.requires_grad]+list(style.parameters())
    opt=torch.optim.AdamW(parameters,lr=1e-4,weight_decay=.02)
    def fit(items,seed):
        rng=random.Random(seed);items=list(items);rng.shuffle(items)
        # Keep dropout disabled; gradients remain enabled.
        model.eval();style.train()
        for i in range(0,len(items),32):
            batch=items[i:i+32]
            t,m,y,_=enc.batch(mixed,batch)
            if len(y)!=len(batch):raise RuntimeError("Training encoding mismatch")
            identities=torch.tensor([mixed[gi]["identity"] for gi,_ in batch],device=DEVICE)
            z,_=forward(model,t,m)
            loss=F.cross_entropy(style(z,m,identities),y)
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(parameters,1.0)
            opt.step()
            if i%1024==0: print("Training",i,len(items),flush=True)
    fit(training_items,130)
    transfer=eval_model(True)
    fit(sample_games(train,a.tal_positions,131),132)
    specialized=eval_model(True)
    report={"split_fingerprint":manifest,"reference":reference,"transfer":transfer,"specialized":specialized,
            "related_training_positions":counts,"internal_modules":modules,
            "trainable_parameters":sum(p.numel() for p in parameters),
            "note":"Exploratory continued transfer from v2.1, then Tal-only specialization. No clean related-only pretraining ablation; fixed rating is not proven disentanglement; no new test split. No checkpoint exported or promoted."}
    Path("tal-v3-transfer-report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
