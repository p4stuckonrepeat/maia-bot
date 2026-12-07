"""Offline ChessDS 79M historical Tal adaptation and paired comparison.

Pinned DSC v0.1.0; uses its verified history checkpoint and encoding. Never
serves predictions, generates browser integration, or promotes a checkpoint.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import chess
import numpy as np
import torch
from torch import nn
from torch.nn.utils import parametrize
import torch.nn.functional as F

from chessds_dsc import DSC, PositionInput
from chessds_dsc.registry import resolve
from tal.train import download_games,tal_games,Encoder,DEVICE
from tal.protocol import partition,fingerprint
from tal.adapters_v23 import choose_items,triples,cache
from tal.history_v24 import post_opening_out_of_book,HistoryAdapter,evaluate,fit
from tal.imitate import build_book
from tal.paired_audit_v23 import paired_interval

MODEL_ID="dsc-79m"

class LowRank(nn.Module):
    def __init__(self,w,rank=4):
        super().__init__()
        self.a=nn.Parameter(torch.randn(rank,w.shape[1],dtype=w.dtype,device=w.device)*.01)
        self.b=nn.Parameter(torch.zeros(w.shape[0],rank,dtype=w.dtype,device=w.device))
        self.scale=1.0/rank
    def forward(self,w):
        return w+self.scale*(self.b@self.a)

def install_adapters(model):
    model.requires_grad_(False)
    modules=[model.blocks[-1].qkv,model.blocks[-1].proj,
             model.blocks[-1].fc1,model.blocks[-1].fc2,model.policy.q,model.policy.k]
    for layer in modules:
        parametrize.register_parametrization(layer,"weight",LowRank(layer.weight))
    return modules

def encode(dsc,games,items):
    """Keep complete historical prefixes; labels never enter model inputs."""
    encoded=[]; targets=[]
    for gi,ply in items:
        board=chess.Board()
        for u in games[gi]["moves"][:ply]:
            board.push_uci(u)
        actual=games[gi]["moves"][ply]
        x=dsc._encode(PositionInput(board,white_elo=2600,black_elo=2600,
                                    time_control="classical",rating_system="fide"))
        pairs=dict(x["legal_pairs"])
        if actual not in pairs:
            raise RuntimeError("Historical target not legal")
        targets.append(pairs[actual])
        encoded.append(x)
    return {
        "tokens":torch.from_numpy(np.stack([e["tokens"] for e in encoded])),
        "legal":torch.from_numpy(np.stack([e["legal"] for e in encoded])).bool(),
        **{k:torch.tensor([e[k] for e in encoded],dtype=torch.float32 if k in ("elo_mover","elo_opp") else torch.long)
            for k in ("elo_mover","elo_opp","tc","rsys","venue","hist_count")},
        "target":torch.tensor(targets,dtype=torch.long)
    }

def batch(data,ids,device):
    y=data["target"][ids].to(device)
    return {k:v[ids].to(device) for k,v in data.items() if k!="target"},y

@torch.no_grad()
def logits_cache(model,data,device,bs=32):
    model.eval()
    out=[]
    for ids in torch.arange(len(data["target"])).split(bs):
        kw,y=batch(data,ids,device)
        z,_=model(**kw)
        if not torch.isfinite(z.gather(1,y[:,None])).all():
            raise RuntimeError("Target logit invalid")
        out.append(torch.where(kw["legal"],z,0).cpu().half())
    # Same cache contract as the offline Maia history research; era isn't used.
    return torch.cat(out),data["legal"],data["target"],torch.zeros(len(data["target"]),dtype=torch.long)

def train_lora(model,train,val,vi,ve,device,epochs=2,bs=16):
    install_adapters(model)
    params=[p for p in model.parameters() if p.requires_grad]
    if not params:raise RuntimeError("No trainable parameters")
    opt=torch.optim.AdamW(params,lr=3e-4,weight_decay=.02)
    generator=torch.Generator().manual_seed(151)
    # Select on NLL, track sequence metrics separately; allow baseline to win.
    best_score=float("inf")
    best=None
    for epoch in range(epochs+1):
        if epoch:
            model.eval()
            for step,ids in enumerate(torch.randperm(len(train["target"]),generator=generator).split(bs)):
                kw,y=batch(train,ids,device)
                z,_=model(**kw)
                loss=F.cross_entropy(z,y)
                if not torch.isfinite(loss):raise RuntimeError("Nonfinite loss")
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(params,1.0)
                opt.step()
                if step%50==0:print("LoRA epoch",epoch,"step",step,flush=True)
        vc=logits_cache(model,val,device)
        score,_,_=evaluate(None,vc,vi,ve)
        print("LoRA validation",epoch,json.dumps(score),flush=True)
        if score["nll"]<best_score:
            best_score=score["nll"]
            best={k:p.detach().cpu().clone() for k,p in model.named_parameters() if p.requires_grad}
    with torch.no_grad():
        for k,p in model.named_parameters():
            if k in best:p.copy_(best[k])
    return best

def report_score(label,model,data,items,eligible,ref,reference_hits):
    score,h,strict=evaluate(model,data,items,eligible)
    score["strict_triple_delta_vs_maia_v21"]=paired_interval(
        [items[s[0]][0] for s in strict.tolist()],
        h[strict].prod(1).tolist(),reference_hits[strict].prod(1).tolist())
    print(label,json.dumps(score),flush=True)
    return score

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--maia-reference",required=True)
    p.add_argument("--train-positions",type=int,default=3000)
    p.add_argument("--validation-positions",type=int,default=2000)
    p.add_argument("--lora-epochs",type=int,default=2)
    a=p.parse_args()
    torch.manual_seed(151)
    torch.set_num_threads(2)
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    ti=choose_items(train,a.train_positions,151)
    vi=choose_items(val,a.validation_positions,89)
    book=build_book(train)
    te=post_opening_out_of_book(train,ti,book)
    ve=post_opening_out_of_book(val,vi,book)
    # Re-evaluate the exact reference on the same positions, rather than
    # comparing figures from different evaluation samples.
    from maia3.uci import Maia3UCIEngine,parse_args
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    ck=torch.load(a.maia_reference,map_location=DEVICE,weights_only=True)
    if ck["info"].get("split_fingerprint")!=manifest:raise RuntimeError("Reference split mismatch")
    eng.model.load_state_dict(ck["model_state_dict"])
    ref_cache=cache(eng.model,Encoder(eng),val,vi)
    ref,h0,_=evaluate(None,ref_cache,vi,ve)
    print("maia_v21",json.dumps(ref),flush=True)
    del eng,ck,ref_cache
    dsc=DSC.load(MODEL_ID,device=DEVICE)
    if not dsc.uses_history:raise RuntimeError("Wrong DSC variant")
    train_data=encode(dsc,train,ti)
    val_data=encode(dsc,val,vi)
    base_train=logits_cache(dsc.model,train_data,DEVICE)
    base_val=logits_cache(dsc.model,val_data,DEVICE)
    report={"base_model":MODEL_ID,"base_weights_sha256":resolve(MODEL_ID).weights_sha256,
            "split_fingerprint":manifest,"train_positions":len(ti),"validation_positions":len(vi),
            "models":{"maia_v21":ref},
            "limitations":"Existing development games and teacher-forced predictions; external DSC pretraining overlap unknown. Elo inputs fixed at 2600, classical context assumed; no strength or authenticity claim from this alone. Exploratory selection, no independent test or automatic promotion."}
    report["models"]["dsc_base"]=report_score("dsc_base",None,base_val,vi,ve,ref,h0)
    history,epoch=fit(base_train,ti,te,base_val,vi,ve,0.0,4)
    report["models"]["dsc_history"]=report_score("dsc_history",history,base_val,vi,ve,ref,h0)
    report["models"]["dsc_history"]["selected_epoch"]=epoch
    del history,base_train,base_val
    lora=train_lora(dsc.model,train_data,val_data,vi,ve,DEVICE,a.lora_epochs)
    tuned_train=logits_cache(dsc.model,train_data,DEVICE)
    tuned_val=logits_cache(dsc.model,val_data,DEVICE)
    report["models"]["dsc_lora"]=report_score("dsc_lora",None,tuned_val,vi,ve,ref,h0)
    hist,epoch=fit(tuned_train,ti,te,tuned_val,vi,ve,0.0,4)
    report["models"]["dsc_lora_history"]=report_score("dsc_lora_history",hist,tuned_val,vi,ve,ref,h0)
    report["models"]["dsc_lora_history"]["selected_epoch"]=epoch
    # Aggregate research results only. Keep the existing API and releases untouched.
    Path("tal-dsc79-research.json").write_text(json.dumps(report,indent=2))
    print("Finished offline comparison",flush=True)

if __name__=="__main__":
    main()
