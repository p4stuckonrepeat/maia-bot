"""Offline v6 continuation experiment: phase-weighted historical likelihood.

Uses the verified previous adapter as initialization, not the live model.
All evaluation sets are previously used research sets. No reserve access,
serving integration, move recommendations, or promotion.
"""
import argparse
import json
from pathlib import Path
import random

import torch
import torch.nn.functional as F

from research.v6_internal import LoRA, cache, examples, output, restore, snapshot
from research.unseen_benchmark import read_games, key, fingerprint, overlap, phase, sequences

def metadata(games):
    rows=[]
    for gi,g in enumerate(games):
        for b,_,_ in examples([g]):
            rows.append({"game":gi,"side":int(b.turn),"ply":b.ply(),"phase":phase(b)})
    return rows

@torch.no_grad()
def measure(net,batches,meta,depth):
    rows=[];offset=0
    for batch in batches:
        p,v=output(net,batch,depth)
        _,_,y,w,_,_=batch
        nll=F.cross_entropy(p,y,reduction="none").tolist()
        vnll=F.cross_entropy(v,w,reduction="none").tolist()
        hits=(p.argmax(1)==y).int().tolist()
        for i,(l,h,vl) in enumerate(zip(nll,hits,vnll)):
            rows.append(dict(meta[offset+i],nll=l,top1=h,wdl_nll=vl))
        offset+=len(y)
    if offset!=len(meta):
        raise ValueError("metadata alignment failed")
    def agg(rr):
        n=len(rr)
        return {"positions":n,"top1":sum(r["top1"] for r in rr)/n,
                "nll":sum(r["nll"] for r in rr)/n,"wdl_nll":sum(r["wdl_nll"] for r in rr)/n} if n else {"positions":0}
    out={k:agg([r for r in rows if pred(r)]) for k,pred in [
        ("all",lambda r:True),("opening",lambda r:r["phase"]=="opening"),
        ("post_opening",lambda r:r["phase"]!="opening"),
        ("middlegame",lambda r:r["phase"]=="middlegame"),
        ("endgame",lambda r:r["phase"]=="endgame")]}
    out["triples"]=sequences(rows,3);out["fives"]=sequences(rows,5)
    return out,rows

def paired(a,b):
    if len(a)!=len(b):
        raise ValueError("misaligned rows")
    groups={}
    for x,y in zip(a,b):
        if any(x[k]!=y[k] for k in ("game","ply","side","phase")):
            raise ValueError("misaligned position")
        if x["phase"]=="opening":
            continue
        d=groups.setdefault(x["game"],[0.,0.,0])
        d[0]+=y["nll"]-x["nll"];d[1]+=y["top1"]-x["top1"];d[2]+=1
    vals=list(groups.values());rng=random.Random(831)
    if not vals:
        return {}
    draws=[[],[]]
    for _ in range(3000):
        s=rng.choices(vals,k=len(vals));n=sum(v[2] for v in s)
        for i in range(2):draws[i].append(sum(v[i] for v in s)/n)
    return {k:[sorted(d)[75],sorted(d)[2924]] for k,d in zip(("post_opening_nll_delta_95ci","post_opening_top1_delta_95ci"),draws)}

def fit(net,tr,tm,dv,dm,depth,opening_weight,epochs):
    params=[p for p in net.parameters() if p.requires_grad]
    opt=torch.optim.AdamW(params,lr=3e-5,weight_decay=.05)
    rng=random.Random(831)
    weights=torch.tensor([opening_weight if r["phase"]=="opening" else 1. for r in tm])
    weights/=weights.mean()
    w_batches=list(weights.split([len(b[2]) for b in tr]))
    initial,_=measure(net,dv,dm,depth)
    best=initial;state=snapshot(net);chosen=0
    for e in range(1,epochs+1):
        ids=list(range(len(tr)));rng.shuffle(ids)
        for i in ids:
            batch=tr[i]
            _,legal,y,w,refp,refv=batch
            p,v=output(net,batch,depth)
            lp=p.log_softmax(-1).masked_fill(~legal,0.)
            distill=-(refp.float().softmax(-1)*lp).sum(-1).mean()
            vdistill=-(refv.softmax(-1)*v.log_softmax(-1)).sum(-1).mean()
            ce=F.cross_entropy(p,y,reduction="none")
            loss=(ce*w_batches[i]).mean()+.5*distill+.5*vdistill
            opt.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(params,1.);opt.step()
        cur,_=measure(net,dv,dm,depth)
        # Match the same guard for both continuation arms; no promotion gate.
        ok=(cur["all"]["top1"]>=initial["all"]["top1"]-.005
            and cur["opening"]["nll"]<=initial["opening"]["nll"]+.015
            and cur["all"]["wdl_nll"]<=initial["all"]["wdl_nll"]+.015
            and cur["fives"]["matches"]>=initial["fives"]["matches"])
        print(json.dumps({"epoch":e,"opening_weight":opening_weight,"eligible":ok,"metrics":cur}),flush=True)
        if ok and cur["post_opening"]["nll"]<best["post_opening"]["nll"]:
            best=cur;state=snapshot(net);chosen=e
    return state,{"selected_epoch":chosen,"development":best}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","prior-pgn","screen-pgn","artifact","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--epochs",type=int,default=2)
    args=a.parse_args()
    prior=list(read_games(args.prior_pgn));sc=list(read_games(args.screen_pgn))
    if len(prior)!=224 or len(sc)!=32 or overlap([key(g) for g in prior],[key(g) for g in sc]):
        raise ValueError("expected prior 224/32 research split")
    ck=torch.load(args.artifact/"results/policy_distill.pt",map_location="cpu",weights_only=True)
    tr0=prior[:192];dv=prior[192:224]
    if ck["train_fingerprint"]!=fingerprint([key(g) for g in tr0]) or ck["dev_fingerprint"]!=fingerprint([key(g) for g in dv]):
        raise ValueError("prior checkpoint data mismatch")
    # Fixed bounded continuation on the original fitting pool; no screen reuse in fitting.
    tr=tr0[:96]
    from server import FrozenPolicy
    dsc=FrozenPolicy(args.assets,2).model;net=dsc.model
    net.requires_grad_(False)
    depth=ck["depth"];rank=ck["rank"]
    if (depth,rank)!=(8,8):
        raise ValueError("unexpected adapter")
    tm=metadata(tr);dm=metadata(dv);sm=metadata(sc)
    tc=cache(dsc,tr,8,depth);dc=cache(dsc,dv,8,depth);scache=cache(dsc,sc,8,depth)
    fm,fr=measure(net,scache,sm,depth)
    fd,_=measure(net,dc,dm,depth)
    for block in net.blocks[-depth:]:
        for name in ("qkv","proj","fc1","fc2"):
            setattr(block,name,LoRA(getattr(block,name),rank))
    if set(ck["lora"])!={n for n,p in net.named_parameters() if p.requires_grad}:
        raise ValueError("adapter mismatch")
    restore(net,ck["lora"])
    initial=snapshot(net)
    vd,_=measure(net,dc,dm,depth);vm,vr=measure(net,scache,sm,depth)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"foundation_development":fd,"v6_development":vd,"foundation_screen":fm,
        "v6_screen":vm,"v6_vs_foundation":paired(fr,vr),"candidates":{},
        "continuation_train_fingerprint":fingerprint([key(g) for g in tr]),
        "development_fingerprint":fingerprint([key(g) for g in dv]),
        "screen_fingerprint":fingerprint([key(g) for g in sc]),
        "limitations":["Previously used development and screen games; not independent final validation.",
        "Opening phase is fullmove <=15, and post-opening streaks use historical prefixes.",
        "No reserve or standalone deployment; no claim of improved attack style."]}
    for name,w in (("uniform_control",1.),("late_weighted",.15)):
        restore(net,initial)
        state,res=fit(net,tc,tm,dc,dm,depth,w,args.epochs)
        restore(net,state)
        cur,rows=measure(net,scache,sm,depth)
        res.update(screen=cur,vs_v6=paired(vr,rows),vs_foundation=paired(fr,rows))
        report["candidates"][name]=res
        torch.save({"lora":state,"rank":rank,"depth":depth,"opening_weight":w,
                    "continuation_train_fingerprint":report["continuation_train_fingerprint"]},args.output/(name+".pt"))
        (args.output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":
    main()
