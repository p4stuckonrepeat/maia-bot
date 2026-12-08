"""Fit-only posterior calibration and pooling of frozen legal move predictors."""
from collections import defaultdict
import argparse
import hashlib
import json
from pathlib import Path

import chess
import numpy as np
import torch

from research.strategic_pilot import king_pressure
from research.unseen_benchmark import phase

BASE="foundation_logits"
ORDER=(BASE,"v6_logits","dsc79_logits","v7_pairs_logits","maia3_logits")
SPECS=("temperature","global_pool","gated_pool")

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def load(path):
    if any("reserve" in x.casefold() for x in path.parts):raise ValueError("reserve disabled for this research runner")
    rows=[json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    ids=[(p["game_id"],p["ply"]) for p in rows]
    if not rows or len(set(ids))!=len(ids):raise ValueError("duplicate or empty reference records")
    return rows

def soft_features(r,probs):
    b=chess.Board(r["fen"])
    n=len(r["moves"]); p=probs[0]
    ent=float(-(p*p.clamp_min(1e-30).log()).sum())/max(1.,np.log(n))
    agree=((probs.argmax(1)==int(p.argmax())).float().mean()).item()
    t=phase(b)
    return [float(t=="opening"),float(t=="endgame"),float(b.is_check()),
            float(p.max()),ent,agree,min(2.,king_pressure(b,b.turn))]

def prepare(rows,keys):
    mx=max(len(r["moves"]) for r in rows)
    z=torch.full((len(rows),len(keys),mx),-1e9,dtype=torch.float64)
    labels=[];x=[]
    for i,r in enumerate(rows):
        moves=r["moves"];b=chess.Board(r["fen"])
        if moves!=sorted(m.uci() for m in b.legal_moves):raise ValueError("legal mask mismatch")
        if r["actual"] not in moves or len(set(moves))!=len(moves):raise ValueError("unaligned target")
        labels.append(moves.index(r["actual"]))
        scores=torch.tensor([r[k] for k in keys],dtype=torch.float64)
        if scores.shape!=(len(keys),len(moves)) or not scores.isfinite().all():
            raise ValueError("invalid reference scores")
        z[i,:,:len(moves)]=scores.log_softmax(1)
        x.append(soft_features(r,z[i,:,:len(moves)].softmax(1)))
    return z,torch.tensor(labels),torch.tensor(x,dtype=torch.float64)

class Pool(torch.nn.Module):
    def __init__(self,mode,n,d):
        super().__init__()
        self.mode=mode
        self.bias=torch.nn.Parameter(torch.tensor(-2. if mode!="temperature" else -1.25,dtype=torch.float64))
        self.mix=torch.nn.Parameter(torch.zeros(max(0,n-1),dtype=torch.float64))
        self.gate=torch.nn.Parameter(torch.zeros(d,dtype=torch.float64))
    def alpha(self,x):
        if self.mode=="temperature":return .9+.45*self.bias.sigmoid().expand(len(x))
        return .45*(self.bias+(x@self.gate if self.mode=="gated_pool" else 0.)).sigmoid().expand(len(x))
    def forward(self,z,x):
        g=self.alpha(x)
        if self.mode=="temperature":return (z[:,0,:]/g[:,None]).log_softmax(1)
        p=z.exp()
        other=(p[:,1:,:]*self.mix.softmax(0)[None,:,None]).sum(1)
        return ((1-g[:,None])*p[:,0,:]+g[:,None]*other).clamp_min(1e-30).log()

def fit(z,y,x):
    center=x.mean(0); scale=x.std(0,unbiased=False).clamp_min(.10)
    xn=((x-center)/scale).clamp(-4,4)
    out={}
    for mode in SPECS:
        if mode!="temperature" and z.shape[1]<2:continue
        model=Pool(mode,z.shape[1],x.shape[1])
        opt=torch.optim.LBFGS(model.parameters(),max_iter=50,line_search_fn="strong_wolfe")
        def closure():
            opt.zero_grad()
            lp=model(z,xn)
            loss=-lp[range(len(y)),y].mean()
            reg=.012*model.gate.square().sum()+.008*model.mix.square().sum()
            value=loss+reg
            value.backward()
            return value
        opt.step(closure)
        with torch.no_grad(): 
            lp=model(z,xn);nll=-float(lp[range(len(y)),y].mean())
            out[mode]={"state":{k:x.tolist() for k,x in model.state_dict().items()},"fit_nll":nll}
    return out,center.tolist(),scale.tolist()

def metrics(rows,p,labels):
    pp=np.asarray(p); tt=labels.numpy(); groups=defaultdict(list)
    for i,r in enumerate(rows):groups[r["game_id"]].append(i)
    output=defaultdict(list)
    for g,ids in groups.items():
        local=defaultdict(lambda:[0.,0.,0.,0.])
        seq=[]
        for i in sorted(ids,key=lambda i:rows[i]["ply"]):
            r=rows[i];b=chess.Board(r["fen"]); ph=phase(b); z=pp[i]
            n=len(r["moves"]); a=int(z[:n].argmax()); truth=int(tt[i])
            h=int(a==truth);nll=-float(z[truth]); bp=float((np.exp(z[:n])**2).sum()-2*np.exp(z[truth])+1)
            pressure=king_pressure(b,b.turn)
            attacking=[]
            for u in (r["moves"][a],r["moves"][truth]):
                m=chess.Move.from_uci(u);c=b.turn;quiet=not b.is_capture(m) and not b.gives_check(m)
                b.push(m);d=king_pressure(b,c)-pressure;b.pop()
                attacking.append((d>=.10-1e-8,quiet and d>=.05-1e-8))
            buckets=["all",ph]
            if ph!="opening":buckets.append("late")
            if b.is_check():buckets.append("in_check")
            for key in buckets:
                l=local[key];l[0]+=h;l[1]+=nll;l[2]+=bp;l[3]+=1
            if ph=="middlegame" and not b.is_check():
                for j,tag in enumerate(("pressure_proxy","quiet_pressure_proxy")):
                    sel,actual=attacking[0][j],attacking[1][j]
                    l=local[tag]
                    l[0]+=int(sel and actual);l[1]+=int(sel and not actual);l[2]+=int(actual);l[3]+=1
            seq.append((r["ply"],ph!="opening",h))
        for w in (3,5):
            for i in range(len(seq)-w+1):
                s=seq[i:i+w]
                if all(t[1] for t in s) and all(t[0]+2==u[0] for t,u in zip(s,s[1:])):
                    l=local[f"late_{w}"];l[0]+=int(all(t[2] for t in s));l[3]+=1
        for n in ("all","opening","middlegame","endgame","late","in_check","late_3","late_5",
                  "pressure_proxy","quiet_pressure_proxy"):
            output[n].append(local[n])
    return {k:np.asarray(v) for k,v in output.items()}

def interval(x,y,k):
    paired=np.random.default_rng(83).integers(len(x),size=(3000,len(x)))
    a=x[paired].sum(1);b=y[paired].sum(1)
    keep=(a[:,3]>0)&(b[:,3]>0)
    if keep.sum()<100:return None
    d=a[keep,k]/a[keep,3]-b[keep,k]/b[keep,3]
    return np.quantile(d,[.025,.975]).tolist()

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for n in ("dev","output"):q.add_argument("--"+n,type=Path,required=True)
    q.add_argument("--screen",type=Path)
    a=q.parse_args();torch.set_num_threads(1)
    dev=load(a.dev)
    keys=[key for key in ORDER if all(key in r for r in dev)]
    if not keys or keys[0]!=BASE:raise ValueError("missing frozen official reference")
    frozen=a.output/"freeze.json"
    if frozen.is_file():
        m=json.loads(frozen.read_text())
        if m["fit_sha256"]!=digest(a.dev) or m["keys"]!=keys:
            raise ValueError("the development set differs from the frozen fit")
        fit_spec,center,scale=m["spec"],m["center"],m["scale"]
    else:
        z,y,x=prepare(dev,keys)
        fit_spec,center,scale=fit(z,y,x)
        a.output.mkdir(parents=True,exist_ok=False)
        m={"spec":fit_spec,"fit_sha256":digest(a.dev),"fit_positions":len(dev),
           "fit_games":len({r["game_id"] for r in dev}),"keys":keys,"center":center,"scale":scale,
           "lowest_fit_nll":min(fit_spec,key=lambda n:fit_spec[n]["fit_nll"]),
           "guard":"temperature .9–1.35; original 150M mass ≥.55 in posterior mixtures"}
        frozen.write_text(json.dumps(m,indent=2,allow_nan=False)+"\n")
    if a.screen is None:return
    screen=load(a.screen)
    if set(r["game_id"] for r in dev)&set(r["game_id"] for r in screen):raise ValueError("fit-screen overlap")
    F,G,H=prepare(screen,keys)
    X=((H-torch.tensor(center))/torch.tensor(scale)).clamp(-4,4)
    predictions={n:F[:,i,:] for i,n in enumerate(keys)}
    for mode,s in fit_spec.items():
        model=Pool(mode,F.shape[1],X.shape[1])
        model.load_state_dict({k:torch.tensor(x,dtype=torch.float64) for k,x in s["state"].items()})
        with torch.no_grad():predictions[mode]=model(F,X)
    fits={k:metrics(screen,p,G) for k,p in predictions.items()}
    rep={}
    for name,value in fits.items():
        t={}
        for cut,x in value.items():
            hits,con,brier,n=x.sum(0)
            if cut.endswith("proxy"):
                t[cut]={"joint_pressure":int(hits),"false_positive":int(con),"actual":int(brier),"positions":int(n)}
                continue
            t[cut]={"n":int(n),"hits":int(hits),"exact":float(hits/n) if n else None}
            if name!=BASE:t[cut]["exact_delta_game_ci95"]=interval(x,fits[BASE][cut],0)
            if not cut.startswith("late_"):
                t[cut].update(nll=float(con/n) if n else None,brier=float(brier/n) if n else None)
                if name!=BASE:t[cut]["nll_delta_game_ci95"]=interval(x,fits[BASE][cut],1)
        t["changed_vs_150m"]=int((predictions[name].argmax(1)!=predictions[BASE].argmax(1)).sum())
        rep[name]=t
    (a.output/"screen.json").write_text(json.dumps({"screen_sha256":digest(a.screen),"models":rep},indent=2,allow_nan=False)+"\n")
    print({k:v["all"] for k,v in rep.items()},flush=True)
if __name__=="__main__":main()
