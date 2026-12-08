"""Offline checkpoint screening on a new game-level split.

The first 224 games are excluded from screening. This is a new development
screen, not the locked final reserve; pretraining overlap remains unknown.
"""
import argparse
import json
from pathlib import Path
import random
import torch

from research.unseen_benchmark import read_games, key, fingerprint, overlap
from research.v6_internal import LoRA, cache, evaluate, examples, output, restore
from research import v6_style

def bootstrap_deltas(base,new,games):
    pairs=[];offset=0
    for g in games:
        n=sum(1 for _ in examples([g]))
        if n:
            pairs.append((sum(new[offset:offset+n])-sum(base[offset:offset+n]),n))
        offset+=n
    if offset!=len(base) or offset!=len(new):
        raise ValueError("position count mismatch")
    rng=random.Random(83);values=[]
    for _ in range(2000):
        s=rng.choices(pairs,k=len(pairs))
        values.append(sum(a for a,b in s)/sum(b for a,b in s))
    values.sort()
    return [values[50],values[1950]]

@torch.no_grad()
def hits(net,batches,depth):
    result=[]
    for batch in batches:
        p,_=output(net,batch,depth)
        result.extend((p.argmax(1)==batch[2]).int().tolist())
    return result

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","excluded-pgn","screen-pgn","artifact","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--kind",choices=["internal","style"],required=True)
    args=a.parse_args()
    prior=list(read_games(args.excluded_pgn));games=list(read_games(args.screen_pgn))
    if len(prior)!=224 or len(games)!=32 or overlap([key(g) for g in prior],[key(g) for g in games]):
        raise ValueError("expected new 32-game screen disjoint from 224 prior games")
    report=json.loads((args.artifact/"results/development.json").read_text())
    manifest=json.loads((args.artifact/"pilot_data/manifest.json").read_text())
    expected_tr=fingerprint([key(g) for g in prior[:192]])
    expected_dev=fingerprint([key(g) for g in prior[192:]])
    if manifest["train_fingerprint"]!=expected_tr or manifest["dev_fingerprint"]!=expected_dev:
        raise ValueError("source archive or training split changed")
    if report["train_fingerprint"]!=expected_tr or report["dev_fingerprint"]!=expected_dev:
        raise ValueError("artifact and manifest disagree")
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    result={"kind":args.kind,"screen_fingerprint":fingerprint([key(g) for g in games]),
            "excluded_fingerprint":fingerprint([key(g) for g in prior]),"games":len(games),"candidates":{},
            "note":"Exploratory screen; no final reserve, no deployment, foundation pretraining overlap unknown."}
    if args.kind=="internal":
        ck=torch.load(args.artifact/"results/policy_distill.pt",map_location="cpu",weights_only=True)
        if ck["train_fingerprint"]!=expected_tr or ck["dev_fingerprint"]!=expected_dev:
            raise ValueError("checkpoint split mismatch")
        net=ref.model.model
        net.requires_grad_(False)
        depth=ck["depth"];rank=ck["rank"]
        batches=cache(ref.model,games,8,depth)
        result["baseline"]=evaluate(net,batches,depth)
        old=hits(net,batches,depth)
        for block in net.blocks[-depth:]:
            for n in ("qkv","proj","fc1","fc2"):
                setattr(block,n,LoRA(getattr(block,n),rank))
        state=ck["lora"]
        if set(state)!={n for n,p in net.named_parameters() if p.requires_grad}:
            raise ValueError("unexpected adapter parameters")
        restore(net,state)
        new=hits(net,batches,depth)
        result["candidates"]["policy_distill"]={"metrics":evaluate(net,batches,depth),
            "paired_top1_delta_95ci":bootstrap_deltas(old,new,games),
            "depth":depth,"rank":rank,"development_selected_epoch":report["candidates"]["policy_distill"]["epoch"]}
    else:
        groups=v6_style.collect(games,ref,None,2000,8)
        result["baseline"]=v6_style.evaluate(None,groups)
        for mode in ("imitation","contrastive","era"):
            ck=torch.load(args.artifact/f"results/{mode}.pt",map_location="cpu",weights_only=True)
            if ck["train_fingerprint"]!=expected_tr or ck["dev_fingerprint"]!=expected_dev:
                raise ValueError("checkpoint split mismatch")
            model=v6_style.Style(groups[0][0][0].shape[1],mode=="era")
            model.load_state_dict(ck["state"],strict=True)
            result["candidates"][mode]={"metrics":v6_style.evaluate(model,groups),
                "development_selected_epoch":report["candidates"][mode]["selected_epoch"]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps(result,indent=2,allow_nan=False),flush=True)
if __name__=="__main__":
    main()
