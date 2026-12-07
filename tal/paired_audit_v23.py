"""Paired offline historical comparison of v2.3 adapters with Tal v2.1."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import random

import torch
import torch.nn.functional as F
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games
from tal.protocol import partition, fingerprint
from tal.adapters_v23 import Adapter, cache, predict, rows, choose_items, triples

@torch.no_grad()
def per_position(adapter, data):
    if adapter is not None:
        adapter.eval()
    hit, top3, nll = [], [], []
    for ids in torch.arange(len(data[2])).split(128):
        z,m,y,e=rows(data,ids)
        logits=predict(adapter,z,m,e)
        if not torch.isfinite(logits.gather(1,y[:,None])).all():
            raise RuntimeError("Historical target was not legal or finite")
        ranked=logits.topk(3,dim=1).indices
        hit.extend((ranked[:,0]==y).float().cpu().tolist())
        top3.extend((ranked==y[:,None]).any(1).float().cpu().tolist())
        nll.extend(F.cross_entropy(logits,y,reduction="none").cpu().tolist())
    return {"top1":hit,"top3":top3,"nll":nll}

def paired_interval(game_ids, candidate, reference, seed=71, repeats=2000):
    """Resample entire games (not individual correlated moves)."""
    if len(game_ids)!=len(candidate) or len(candidate)!=len(reference) or not game_ids:
        raise ValueError("Nonempty paired observations required")
    grouped=defaultdict(lambda:[0.0,0])
    for g,a,b in zip(game_ids,candidate,reference):
        grouped[g][0]+=a-b
        grouped[g][1]+=1
    clusters=list(grouped.values())
    point=sum(x[0] for x in clusters)/sum(x[1] for x in clusters)
    rng=random.Random(seed)
    draws=[]
    for _ in range(repeats):
        chosen=rng.choices(clusters,k=len(clusters))
        draws.append(sum(x[0] for x in chosen)/sum(x[1] for x in chosen))
    draws.sort()
    return {"delta":point,"ci95":[draws[int(.025*(repeats-1))],draws[int(.975*(repeats-1))]],
            "games":len(clusters),"n":len(game_ids)}

def compare(items, data, candidate, reference):
    groups=defaultdict(list)
    for i,(_,ply) in enumerate(items):
        groups["all"].append(i)
        groups[f"era:{int(data[3][i])}"].append(i)
        if ply>=30:
            groups["post-opening"].append(i)
    output={}
    for group,ids in groups.items():
        games=[items[i][0] for i in ids]
        output[group]={}
        for key in ("top1","top3","nll"):
            a=[candidate[key][i] for i in ids]
            b=[reference[key][i] for i in ids]
            output[group][key]={"candidate":sum(a)/len(a),"reference":sum(b)/len(b),
                                **paired_interval(games,a,b)}
    seq=triples(items).tolist()
    if seq:
        a=[float(all(candidate["top1"][i] for i in s)) for s in seq]
        b=[float(all(reference["top1"][i] for i in s)) for s in seq]
        output["three-consecutive"]={"top1":{"candidate":sum(a)/len(a),"reference":sum(b)/len(b),
                **paired_interval([items[s[0]][0] for s in seq],a,b)}}
    return output

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reference",required=True)
    p.add_argument("--adapters",required=True)
    p.add_argument("--positions",type=int,default=3000)
    args=p.parse_args()
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    items=choose_items(val,args.positions,79)
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    enc=Encoder(eng)
    base=cache(eng.model,enc,val,items)
    ck=torch.load(args.reference,map_location=DEVICE,weights_only=True)
    if ck["info"].get("split_fingerprint")!=manifest:
        raise RuntimeError("Reference archive mismatch")
    eng.model.load_state_dict(ck["model_state_dict"])
    tuned=cache(eng.model,enc,val,items)
    if not all(torch.equal(a,b) for a,b in zip(base[1:],tuned[1:])):
        raise RuntimeError("Unpaired inputs")
    ref=per_position(None,tuned)
    report={"split":"existing validation/development","split_fingerprint":manifest,
            "note":"Paired 95% percentile bootstrap intervals clustered by game; exploratory, not multiplicity adjusted or a fresh independent test. Teacher-forced historical decisions only. Positive accuracy deltas and negative NLL deltas indicate improvement.",
            "comparisons":{"base_maia":compare(items,base,per_position(None,base),ref)}}
    paths=sorted(Path(args.adapters).glob("**/adapter-*.pt"))
    if len(paths)!=3:
        raise RuntimeError("Expected three adapter artifacts")
    for path in paths:
        ck=torch.load(path,map_location=DEVICE,weights_only=True)
        if ck["split_fingerprint"]!=manifest:
            raise RuntimeError("Adapter archive mismatch")
        adapter=Adapter(base[0].shape[1],rank=ck["rank"],conditioned=ck["conditioned"]).to(DEVICE)
        adapter.load_state_dict(ck["adapter_state"])
        result=compare(items,base,per_position(adapter,base),ref)
        report["comparisons"][path.stem]=result
        overall=result["all"]["top1"]
        print(f"{path.stem}: historical top1 {overall['candidate']:.2%} vs v2.1 {overall['reference']:.2%}; paired delta {overall['delta']:+.2%}; interval {overall['ci95']}",flush=True)
    Path("tal-v23-paired-audit.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
