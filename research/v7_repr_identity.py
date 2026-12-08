"""Fit-only controlled player-identification probes; not a move selector."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
import torch

def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def norm(x,y):
    a=x.mean(0); b=x.std(0).clip(1e-5)
    return (x-a).clip(-8*b,8*b)/b,(y-a).clip(-8*b,8*b)/b

def resid(c,t,x,y):
    c=np.c_[np.ones(len(c)),c];t=np.c_[np.ones(len(t)),t]
    w=np.linalg.solve(c.T@c+np.eye(c.shape[1])*10,c.T@x)
    return norm(x-c@w,y-t@w)

def slopes(x):
    h=x["history"];g=x["history_global"];m=x["history_mask"]
    first=m.argmax(1); ix=np.arange(len(first)); z=h[:,:,g.shape[-1]:]
    n=m.sum(1,keepdims=True)
    mask=m[:,:,None]; gm=(g*mask).sum(1)/n
    current=g[:,-1]; oldest=g[ix,first]
    line_current=z[:,-1]
    line_mean=(z*mask).sum(1)/n
    line_first=z[ix,first]
    return np.c_[current-gm,current-oldest,gm],np.c_[line_current-line_mean,line_current-line_first,line_mean]

def linear(tr,te,lab,nclass,ridge=.025):
    x=torch.tensor(tr,dtype=torch.float64); xx=torch.tensor(te,dtype=torch.float64)
    y=torch.tensor(lab)
    w=torch.nn.Parameter(torch.zeros((x.shape[1],nclass),dtype=x.dtype))
    b=torch.nn.Parameter(torch.zeros(nclass,dtype=x.dtype))
    optim=torch.optim.LBFGS([w,b],max_iter=55,line_search_fn="strong_wolfe")
    def closure():
        optim.zero_grad()
        loss=torch.nn.functional.cross_entropy(x@w+b,y)+ridge*w.square().sum()
        loss.backward()
        return loss
    optim.step(closure)
    return (xx@w.detach()+b.detach()).log_softmax(1).numpy()

def shuffle_players(t,y):
    groups=defaultdict(list)
    for k,i in indexes(t["game"]).items():
        v=t["confound"][i[0]]
        v0=(int((15*v[0]+1970+1e-4)//5),bool(v[6]),bool(v[3]),bool(v[5]))
        groups[v0].append((i,int(y[i[0]])))
    rng=np.random.default_rng(59)
    ans=y.copy()
    for gs in groups.values():
        old=np.asarray([a for _,a in gs]); newer=rng.permutation(old)
        for (i,_),p in zip(gs,newer,strict=True):ans[i]=p
    return ans,int(np.sum(ans!=y))

def indexes(keys):
    d=defaultdict(list)
    for i,k in enumerate(keys):d[str(k)].append(i)
    return d

def per_game(logp,te,y,mask=None):
    if mask is None:mask=np.ones(len(y),dtype=bool)
    by={}
    for k,sub in indexes(te["game"]).items():
        ids=[i for i in sub if mask[i]]
        if not ids:continue
        lab=y[ids[0]]
        if not all(y[i]==lab for i in ids):raise ValueError("inconsistent game player")
        a=logp[ids].mean(0)
        lp=a-np.logaddexp.reduce(a)
        by[k]=(float(a.argmax()==lab),-float(lp[lab]),int(lab),te["event"][ids[0]],int(a.argmax()))
    return by

def metrics(g,classes):
    v=np.asarray([x[:3] for x in g.values()]) if g else np.empty((0,3))
    n=len(v)
    matrix=np.zeros((len(classes),len(classes)),dtype=np.int64)
    for x in g.values():matrix[x[2],x[4]]+=1
    return {"games":n,"accuracy":float(v[:,0].mean()) if n else None,"nll":float(v[:,1].mean()) if n else None,
            "by_player_count":{name:int(matrix[i].sum()) for i,name in enumerate(classes)},"confusion":matrix.tolist()}

def interval(a,b,group):
    if a.keys()!=b.keys():raise ValueError("different compared games")
    buckets=defaultdict(list)
    for k,x in a.items():
        y=b[k]
        buckets[x[3] if group=="event" else k].append([x[0]-y[0],x[1]-y[1],1])
    v=np.asarray([np.sum(x,axis=0) for x in buckets.values()])
    if len(v)<4:return None
    ids=np.random.default_rng(71).integers(len(v),size=(3000,len(v)))
    s=v[ids].sum(1)
    return {"clusters":len(v),"accuracy_ci95":np.quantile(s[:,0]/s[:,2],[.025,.975]).tolist(),
            "nll_ci95":np.quantile(s[:,1]/s[:,2],[.025,.975]).tolist()}

def rated_support(t,v):
    # Predeclared test subset: known two Elo values and at least three
    # games for every player in a matched rating/era/side-era train cell.
    def key(c):
        return (int((c[0]*15+1970+1e-4)//5),int((c[2]*350+2500+1e-4)//150),
                int((c[4]*350+2500+1e-4)//150),bool(c[6]))
    counts=defaultdict(lambda:defaultdict(set))
    for c,p,g in zip(t["confound"],t["player"],t["game"],strict=True):
        if c[3] and c[5]:counts[key(c)][str(p)].add(str(g))
    classes=set(map(str,t["player"]))
    return np.array([bool(c[3] and c[5]) and all(len(counts[key(c)][p])>=3 for p in classes)
                 for c in v["confound"]])

def latents(path,x):
    r=np.load(path,allow_pickle=False)
    names=("representation","embedding","z","features")
    key=next((k for k in names if k in r.files),None)
    if not key:raise ValueError("latent column not found")
    if len(r[key])!=len(x["game"]) or not np.array_equal(r["game"].astype(str),x["game"].astype(str)) or not np.array_equal(r["ply"],x["ply"]):
        raise ValueError("latent joins must align by game and ply")
    return r[key]

def run(a):
    t=np.load(a.data/"train.npz",allow_pickle=False);s=np.load(a.data/"screen.npz",allow_pickle=False)
    classes=sorted(set(t["player"].tolist()))
    if set(classes)!=set(s["player"].tolist()):raise ValueError("identity class support mismatch")
    idx={x:i for i,x in enumerate(classes)};y=np.array([idx[x] for x in t["player"]]);z=np.array([idx[x] for x in s["player"]])
    tm,sm=norm(t["confound"][:,:7],s["confound"][:,:7])
    tc,sc=norm(np.c_[t["confound"],t["history_global"][:,-1]],np.c_[s["confound"],s["history_global"][:,-1]])
    tg,tl=slopes(t);vg,vl=slopes(s)
    rg,sg=resid(tc,sc,tg,vg)
    rl,sl=resid(tc,sc,tl,vl)
    yy,altered=shuffle_players(t,y)
    arms={"metadata_only":(tm,sm,y),"position_controls":(tc,sc,y),
          "plus_temporal":(np.c_[tc,rg],np.c_[sc,sg],y),
          "plus_temporal_lineage":(np.c_[tc,rg,rl],np.c_[sc,sg,sl],y),
          "shuffled_player_control":(np.c_[tc,rg,rl],np.c_[sc,sg,sl],yy)}
    if a.latent_dir:
        l=latents(a.latent_dir/"ordered.train.representation.npz",t)
        r=latents(a.latent_dir/"ordered.screen.representation.npz",s)
        ll,rr=resid(tc,sc,l,r)
        arms["plus_learned_history"]=(np.c_[tc,ll],np.c_[sc,rr],y)
    mask_r=(s["confound"][:,3]>0)&(s["confound"][:,5]>0)
    mask_s=rated_support(t,s)
    sectors={"all":None,"both_elos":mask_r,"strict_common_rated_cells":mask_s}
    systems={n:linear(a,b,l,len(classes)) for n,(a,b,l) in arms.items()}
    rep={}
    for name,mask in sectors.items():
        rows={k:per_game(logp,s,z,mask) for k,logp in systems.items()}
        ref=rows["position_controls"]
        rep[name]={k:metrics(val,classes)|{"versus_position_controls":interval(val,ref,"event"),
                                         "game_sensitivity":interval(val,ref,"game")}
                   for k,val in rows.items()}
    return {"classes":classes,"fit_feature_sha256":digest(a.data/"train.npz"),
       "screen_feature_sha256":digest(a.data/"screen.npz"),"shuffled_label_rows":altered,
       "data":rep,"notes":["Fit-only linear residualization and fixed-capacity ridge probes; whole-game classification aggregates causal rows.",
       "Metadata-only classification includes Elo availability to disclose a nuisance, not to infer style.",
       "Strict rated support requires known ratings, same 5-year era, 150-point actor/opponent Elo bins and color with at least three training games per actor.",
       "Event bootstrap conditional on observed nine clusters; no causal identity claim and no policy adaptation."]}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("--data",type=Path,required=True);q.add_argument("--output",type=Path,required=True)
    q.add_argument("--latent-dir",type=Path)
    a=q.parse_args();torch.set_num_threads(1)
    s=run(a)
    with a.output.open("x") as f:json.dump(s,f,indent=2,allow_nan=False);f.write("\n")
    print({k:{n:(x["games"],x["accuracy"],x["nll"]) for n,x in v.items()} for k,v in s["data"].items()},flush=True)
if __name__=="__main__":main()
