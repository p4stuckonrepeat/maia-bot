"""Offline historical strategic-memory evaluation; completed PGNs only.

Retrieval is restricted to training-game contexts. No serving interface.
"""
import argparse
import json
from pathlib import Path
import math
import torch
from research import v6_historical_calibration as h
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap
from research.v6_historical_calibration import NAMES

def memory_rows(groups):
    rows=[r for g in groups for r in g]
    return (torch.stack([r["ctx"] for r in rows]),
            torch.stack([r["f"][r["y"]] for r in rows]),
            torch.stack([r["mask"] for r in rows]).float(),
            torch.tensor([r["game"] for r in rows]))

class HistoricalMemory:
    """Contextual motif frequencies, with shrinkage for sparse neighborhoods."""
    def __init__(self,groups,k=64,shrink=16.):
        self.x,self.y,self.mask,self.game=memory_rows(groups)
        self.discrete=self.x[:,:4].bool()
        self.k=k
        self.shrink=shrink
        self.scale=self.x.std(0,unbiased=False).clamp_min(.15)
        self.prior=(self.y*self.mask).sum(0)/self.mask.sum(0).clamp_min(1)
        self.x=self.x/self.scale
    def rates(self,r):
        q=r["ctx"]/self.scale
        d=(self.x-q).square().sum(1)
        # Restrict to matching phase/check status if sufficient examples exist.
        eligible=(self.discrete==r["ctx"][:4].bool()).all(1)
        if eligible.sum()>=8:
            d=d.masked_fill(~eligible,float("inf"))
        n=min(self.k,int(torch.isfinite(d).sum()))
        values,ids=d.topk(n,largest=False)
        w=torch.exp(-values.clamp_max(30)/2)[:,None]*self.mask[ids]
        total=w.sum(0)
        rates=((w*self.y[ids]).sum(0)+self.shrink*self.prior)/(total+self.shrink)
        return rates,total
    def correction(self,r,strength):
        base=r["z"].softmax(0)@r["f"]
        target,support=self.rates(r)
        # Damp unreliable or unavailable motifs; no fixed aggression bonus.
        target=target.clamp(.01,.99)
        base=base.clamp(.01,.99)
        delta=(torch.logit(target)-torch.logit(base)).clamp(-1.,1.)
        delta=delta*r["mask"]*(support/(support+self.shrink))
        return strength*(r["f"]@delta)

def augment(groups,mem,calibration=None):
    out=[]
    with torch.no_grad():
        for group in groups:
            rr=[]
            for r in group:
                s=dict(r)
                if calibration is not None:
                    s["z"]=calibration(r)
                s["memory_correction"]=mem.correction(s,1.)
                rr.append(s)
            out.append(rr)
    return out

class Correction:
    def __init__(self,strength):
        self.strength=strength
    def __call__(self,r):
        return r["z"]+self.strength*r["memory_correction"]

def compact(m):
    a=m["buckets"]["all"]
    return {"top1":a["top1"],"nll":a["nll"],"positions":a["n"],
            "conditional_rate_mae":m["conditional_rate_mae"],
            "motifs":a["motifs"],
            "realized_sustained_deficit":m["buckets"].get("realized_sustained_deficit",{}),
            "realized_quiet_preparation":m["buckets"].get("realized_quiet_preparation",{})}

def run(args):
    tr=list(distinct(read_games(args.train_pgn)));dv=list(distinct(read_games(args.dev_pgn)))
    prior=list(distinct(read_games(args.prior_pgn)));sc=list(distinct(read_games(args.screen_pgn)))
    if (len(tr),len(dv),len(prior),len(sc))!=(192,32,288,32):
        raise ValueError("unexpected split counts")
    if [key(g) for g in prior[:224]]!=[key(g) for g in tr+dv] or overlap([key(g) for g in prior],[key(g) for g in sc]):
        raise ValueError("unexpected overlap or split order")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    tg=h.collect(tr,ref);dg=h.collect(dv,ref)
    mem=HistoricalMemory(tg)
    dev=augment(dg,mem)
    base=h.metrics(None,dev)
    results={}
    for strength in (0.,.25,.5,1.,2.):
        m=h.metrics(Correction(strength),dev)
        eligible=m["buckets"]["all"]["top1"]>=base["buckets"]["all"]["top1"]-.005 and m["buckets"]["all"]["nll"]<=base["buckets"]["all"]["nll"]+.01
        results[str(strength)]={"strength":strength,"eligible":eligible,"metrics":compact(m)}
    selected=min((x for x in results.values() if x["eligible"]),key=lambda x:x["metrics"]["nll"]+2*x["metrics"]["conditional_rate_mae"])["strength"]
    args.output.mkdir(parents=True,exist_ok=False)
    report={"train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "excluded_fingerprint":fingerprint([key(g) for g in prior]),"screen_fingerprint":fingerprint([key(g) for g in sc]),
            "development":results,"selected_strength":selected,
            "limitations":["Context vectors are coarse phase/material/pressure descriptors, not full board embeddings.",
                           "Motif rates are shallow proxies; retrieval uses only historical train games.",
                           "New screen is disjoint from first 288 games, not a certified pretraining-free reserve.",
                           "Teacher-forced completed games only; no live opponent integration."]}
    (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    screen=augment(h.collect(sc,ref),mem)
    report["screen"]={"foundation":compact(h.metrics(None,screen)),
                      "selected_memory":compact(h.metrics(Correction(selected),screen))}
    (args.output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({"selected_strength":selected,"screen":{k:{m:v[m] for m in ("top1","nll","positions","conditional_rate_mae")} for k,v in report["screen"].items()}},indent=2),flush=True)

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","prior-pgn","screen-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    run(a.parse_args())

if __name__=="__main__":
    main()
