"""Quick independent-of-pilot holdout check, not the locked final reserve."""
import argparse
import hashlib
import json
from pathlib import Path
import torch

from research.unseen_benchmark import read_games, key, fingerprint, overlap
from research.strategic_pilot import Residual, cache, metrics, paired_ci
from research.plan_multitask import PlanNet, collect, evaluate

def load_report(path):
    return json.loads((path/"development.json").read_text())

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","data","strategic","planning","output"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    tr=list(read_games(a.data/"train.pgn"))
    all_dev=list(read_games(a.data/"dev.pgn"))
    dev,hold=all_dev[:16],all_dev[16:]
    if len(tr)!=64 or len(dev)!=16 or len(hold)!=12:
        raise ValueError("unexpected pilot partition sizes")
    if overlap([key(g) for g in tr+dev],[key(g) for g in hold]):
        raise ValueError("holdout overlap")
    ar,br=load_report(a.strategic),load_report(a.planning)
    for r in (ar,br):
        if r["train_fingerprint"]!=fingerprint([key(g) for g in tr]) or r["dev_fingerprint"]!=fingerprint([key(g) for g in dev]):
            raise ValueError("original training/development corpus changed")
    # Freeze all selections by existing development scores, before holdout inference.
    an=max(ar["candidates"],key=lambda n:(ar["candidates"][n]["candidate"]["top1"],-ar["candidates"][n]["candidate"]["nll"]))
    bn=max(br["candidates"],key=lambda n:(br["candidates"][n]["candidate"]["top1"],-br["candidates"][n]["candidate"]["policy_nll"]))
    vn=min(br["candidates"],key=lambda n:br["candidates"][n]["candidate"]["wdl_brier"])
    selections={"strategic":an,"planning_policy":bn,"planning_value":vn}
    report={"selections":selections,"holdout_games":len(hold),"holdout_fingerprint":fingerprint([key(g) for g in hold]),
            "checkpoint_sha256":{k:hashlib.sha256(((a.strategic if k=="strategic" else a.planning)/(n+".pt")).read_bytes()).hexdigest() for k,n in selections.items()},
            "note":"Disjoint from these pilot train/dev games; prior experiments and foundation pretraining overlap unknown. Small exploratory check, not a release gate or final reserve."}
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,2)
    ck=torch.load(a.strategic/(an+".pt"),weights_only=True,map_location="cpu")
    groups=cache(hold,ref,"Tal",ck["window"])
    net=Residual(groups[0][0][0].shape[1]);net.load_state_dict(ck["state"]);net.eval()
    base,cand=metrics(None,groups),metrics(net,groups)
    report["strategic"]={"baseline":base,"candidate":cand,"paired_top1_delta_95ci":paired_ci(cand,base)}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False))
    groups=collect(hold,ref,"Tal")
    row=groups[0][0]
    report["planning"]={"baseline":evaluate(None,groups)}
    for label,n in (("policy",bn),("value",vn)):
        ck=torch.load(a.planning/(n+".pt"),weights_only=True,map_location="cpu")
        model=PlanNet(row[0].shape[1],row[2].shape[1],adapt_opponent=ck["adapt_opponent"])
        model.load_state_dict(ck["state"],strict=True);model.eval()
        report["planning"][label]=evaluate(model,groups)
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False),flush=True)

if __name__=="__main__":
    main()
