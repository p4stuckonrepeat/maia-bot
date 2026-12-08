"""Frozen conditioning check on the separately preserved earlier Tal screen."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

from research.v7_repr_features import game, filehash, TARGET_NAMES
from research.v7_repr_model import Hierarchy,PlayerHead,read,metric,bootstrap,err

def load_weights(m,p,name):
    m.load_state_dict({k.split("::",1)[1]:torch.from_numpy(p[k]) for k in p.files if k.startswith(name+"::")})
    return m.eval()

def features(a):
    rows=[]; ids=set(); events=set(); fen=set()
    for part in ("train","dev","screen"):
        f=np.load(a.features/(part+".npz"),allow_pickle=False)
        ids.update(map(str,f["game"]));events.update(map(str,f["event"]));fen.update(map(str,f["fen"]))
    # Explicit file arg rather than scanning any earlier corpus directory.
    if a.external.name!="external_tal_screen.jsonl":
        raise ValueError("use only the separately preserved external Tal screen")
    for line in a.external.read_text().splitlines():
        obj=json.loads(line)
        if obj["player"]!="Tal" or obj["game_id"] in ids or obj["event_key"] in events:
            raise ValueError("unexpected external overlap or actor")
        rows.extend(r for r in game(obj,8) if r["fen"] not in fen)
    path=a.output/"external.npz"
    np.savez_compressed(path,**{k:np.asarray([r[k] for r in rows]) for k in rows[0]})
    return path

def use(a,path,kind):
    model_path=a.models/kind
    m=json.loads((model_path/"report.json").read_text())
    sha_expected=m["data"]["train"]["sha256"]
    if sha_expected!=filehash(a.features/"train.npz"):raise ValueError("wrong normalized training cache")
    s=read(path,m["global_only"],m["drop_era_ratings"])
    p=np.load(model_path/"ordered.npz",allow_pickle=False)
    norms={k[6:]:torch.from_numpy(p[k]) for k in p.files if k.startswith("norm::")}
    s["x"]=((s["x"]-norms["x_mean"])/norms["x_scale"]).clamp(-8,8).masked_fill(~s["maskx"][:,:,None],0)
    s["yn"]=((s["y"]-norms["y_mean"])/norms["y_scale"]).masked_fill(~s["m"],0)
    s["c"]=((s["c"]-norms["confound_mean"])/norms["confound_scale"]).clamp(-8,8)
    width=m["width"]; c=s["c"].shape[1];t=s["yn"].shape[1]*s["yn"].shape[2]
    h=load_weights(Hierarchy(s["x"].shape[-1],c,t,width),p,"encoder")
    vocab=m["vocab"]; num=len(vocab)
    s["id"]=torch.tensor([vocab[str(p)] for p in s["actor"]])
    with torch.no_grad():
        encoded=h.encode(s["x"],s["maskx"])
        result={}
        for name in ("identity","none","shuffled"):
            head=load_weights(PlayerHead(width,c,num,t),p,name)
            id=s["id"] if name!="none" else torch.zeros_like(s["id"])
            result[name]=err(head(encoded,s["c"],id).reshape(s["yn"].shape),s["yn"])
            if name=="identity":
                wrong=[head(encoded,s["c"],torch.full_like(id,i)).reshape(s["yn"].shape)
                       for k,i in vocab.items() if k!="Tal"]
                result["wrong"]=err(wrong,s["yn"])
    return {"scores":{n:metric(x,s["m"],s)["all"] for n,x in result.items()},
            "id_vs":{n:bootstrap(result["identity"]-x,s["m"],s["game"]) for n,x in result.items() if n!="identity"},
            "weights_sha256":filehash(model_path/"ordered.npz"),"games":len(set(s["game"])),"rows":len(s["y"])}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ("features","models","external","output"):q.add_argument("--"+n,type=Path,required=True)
    a=q.parse_args();torch.set_num_threads(1)
    a.output.mkdir(parents=True,exist_ok=False)
    p=features(a)
    out={"external_sha256":filehash(a.external),"features_sha256":filehash(p),
         "models":{k:use(a,p,k) for k in ("global","lineage","global-no-era-rating")},
         "scope":"Distinct earlier Tal-only screen, not novel to every prior project; no role comparison with other grandmasters. No weights updated."}
    with (a.output/"report.json").open("x") as f:json.dump(out,f,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps(out,indent=2),flush=True)
if __name__=="__main__":main()
