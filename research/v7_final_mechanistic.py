"""Frozen ChessDS layer probes and same-board history/token interventions."""
from collections import defaultdict
import argparse
import hashlib
import json
from pathlib import Path

import chess
import numpy as np
import torch

from chessds_dsc.encoding import orient, repetition_flags
from chessds_dsc.predictor import PositionInput
from research.unseen_benchmark import read_games, key
from research.v7_repr_chessds import boards,choose_rows,projection,pool,ridge,target
from research.v7_repr_features import TARGET_NAMES,HORIZONS

LAYERS=(4,8,12,16)
ABLATE_LAYERS=(4,12)

def patch_squares(b,which):
    k=b.king(not b.turn)
    if k is None:raise ValueError("no king on the board")
    ring=sorted(chess.scan_forward(chess.BB_KING_ATTACKS[k]|chess.BB_SQUARES[k]))
    if which=="ring":chosen=ring
    elif which=="far":
        chosen=sorted((u for u in chess.SQUARES if u not in ring),
            key=lambda u:(-chess.square_distance(u,k),orient(u,b.turn==chess.WHITE)))[:len(ring)]
    else: raise ValueError("unknown intervention")
    return [orient(s,b.turn==chess.WHITE) for s in chosen]

def pooled(x,p):
    return pool(torch.nn.functional.layer_norm(x,(x.shape[-1],)),p).cpu().numpy()

def compare_scores(base,other,legal,actual):
    n=np.asarray([base.moves[u] for u in legal],dtype=np.float64).clip(1e-30)
    r=np.asarray([other.moves[u] for u in legal],dtype=np.float64).clip(1e-30)
    n/=n.sum();r/=r.sum()
    return [float((n*(np.log(n)-np.log(r))).sum()),float(np.argmax(n)!=np.argmax(r)),
            float(np.log(n[actual])-np.log(r[actual])),float(np.abs(n-r).sum()*.5)]

def measure(ref,positions,labels,requests,batch,do_ablations,patch_rows):
    net=ref.model.model; project=projection(net.cfg.width,8)
    produced=defaultdict(list); current={}
    def capture(layer):
        def fn(m,x,y):current[layer]=y.detach()
        return fn
    original=[net.blocks[i-1].register_forward_hook(capture(i)) for i in LAYERS]
    interventions=defaultdict(list); l2=[]
    try:
        for i in range(0,len(positions),batch):
            bb=positions[i:i+batch];rr=requests[i:i+batch]
            inp=[PositionInput(b,repetition=repetition_flags(b)) for b in bb]
            history=ref.model.predict_batch(inp)
            hist_states=dict(current)
            for k,x in hist_states.items():produced[f"block_{k}"].append(pooled(x,project))
            if do_ablations:
                empty=ref.model.predict_batch([PositionInput(b,use_history=False,repetition=repetition_flags(b)) for b in bb])
                empty_states=dict(current)
                for k,x in empty_states.items():produced[f"block_{k}_no_history"].append(pooled(x,project))
                end=min(len(bb),max(0,patch_rows-i))
                comparisons={"no_history":empty}
                for layer in ABLATE_LAYERS if end else ():
                    for mode in ("ring","far"):
                        ids=[patch_squares(b,mode) for b in bb[:end]]
                        def patch(m,x,y):
                            z=y.clone()
                            for j,pp in enumerate(ids):z[j,pp]=empty_states[layer][j,pp]
                            return z
                        handle=net.blocks[layer-1].register_forward_hook(patch)
                        try: comparisons[f"block{layer}_{mode}"]=ref.model.predict_batch(inp[:end])
                        finally:handle.remove()
                for j,b in enumerate(bb):
                    r=rr[j];legal=sorted(m.uci() for m in b.legal_moves)
                    if set(legal)!=set(history[j].moves) or set(legal)!=set(empty[j].moves) or empty[j].inputs.history_boards:
                        raise ValueError("history ablation changed legal support or was not applied")
                    if empty[j].inputs.repetition!=history[j].inputs.repetition:
                        raise ValueError("repetition mismatch")
                    u=labels[r["game_id"],r["ply"]]; a=legal.index(u)
                    for n,s in comparisons.items():
                        if j>=len(s):continue
                        if set(legal)!=set(s[j].moves):raise ValueError("token patch illegal")
                        interventions[n].append((r["game_id"],r["event"],compare_scores(history[j],s[j],legal,a)))
                for k in LAYERS:
                    dist=(hist_states[k]-empty_states[k]).square().mean((1,2)).sqrt().tolist()
                    l2.extend((k,v) for v in dist)
            if i==0 or (i//batch)%5==4:print(i+len(bb),"/",len(positions),flush=True)
    finally:
        for h in original:h.remove()
    return {k:np.concatenate(v) for k,v in produced.items()},interventions,l2

def match_npz(a,part,limit,pergame):
    p=a.features/(part+".npz")
    d=np.load(p,allow_pickle=False)
    ix=choose_rows(d,limit,pergame)
    rr=[dict(game_id=str(d["game"][i]),ply=int(d["ply"][i]),fen=str(d["fen"][i]),
       mover_white=bool(d["side"][i]),event=str(d["event"][i])) for i in ix]
    path=a.pgn/(part+".pgn")
    bv,manifest=boards([path],rr)
    needed={(r["game_id"],r["ply"]) for r in rr}; y={}
    for g in read_games(path):
        sc=key(g);ident=hashlib.sha256(" ".join(sc).encode()).hexdigest()
        for i,u in enumerate(sc):
            if (ident,i) in needed:y[ident,i]=u
    if y.keys()!=needed:raise ValueError("missing target move")
    return bv,y,rr,{k:d[k][ix] for k in d.files if d[k].ndim and len(d[k])==len(d["game"])}

def standard(t):
    return np.c_[t["confound"],t["history"][:,-1]]

def bootstrap(v,ids):
    gr=defaultdict(list)
    for x,k in zip(v,ids,strict=True):gr[str(k)].append(x)
    b=np.asarray([[np.nansum(l),np.isfinite(l).sum()] for l in gr.values()])
    if len(b)<4:return None
    d=b[np.random.default_rng(551).integers(len(b),size=(2000,len(b)))].sum(1)
    n=d[:,1]>0
    return np.quantile(d[n,0]/d[n,1],[.025,.975]).tolist()

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("features","pgn","assets","output"):a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--threads",type=int,default=2)
    a.add_argument("--patch-rows",type=int,default=48)
    o=a.parse_args()
    o.output.mkdir(parents=True,exist_ok=False)
    from server import FrozenPolicy
    ref=FrozenPolicy(o.assets,o.threads)
    data={}; fs={}; cause={};delta=[]
    for n,lim in (("train",360),("dev",150),("screen",172)):
        b,y,r,d=match_npz(o,n,lim,3)
        f,cc,dd=measure(ref,b,y,r,12,n=="screen",o.patch_rows)
        fs[n]=f;data[n]=d
        if n=="screen":cause=cc;delta=dd
    # Fixed pooled same-dimensional layer probes, identical fit and dev selection.
    p=("train","dev","screen")
    y=[target(data[n]) for n in p]
    x={n:standard(data[n]) for n in p}
    basecols=(0,1,2,5,6,7,8,9,10,11)
    wanted=[i for i in range(len(TARGET_NAMES)*3) if i%len(TARGET_NAMES) in basecols]
    yy=[(a[:,wanted],b[:,wanted]) for a,b in y]
    results={}
    base,_,_=ridge([x[n] for n in p],yy)
    for layer in LAYERS:
        k=f"block_{layer}"
        z=[np.c_[x[n],fs[n][k]] for n in p]
        err,_,_=ridge(z,yy)
        diff=(err-base)
        per=np.array([np.nanmean(d) if np.isfinite(d).any() else np.nan for d in diff])
        results[k]={"base_nmse":float(np.nanmean(base)),"pooled_nmse":float(np.nanmean(err)),
           "delta":float(np.nanmean(diff)),"paired_game95":bootstrap(per,data["screen"]["game"]),
           "targets":{f"t+{HORIZONS[j//len(TARGET_NAMES)]}:{TARGET_NAMES[j%len(TARGET_NAMES)]}":
                {"n":int(np.isfinite(diff[:,c]).sum()),"delta":float(np.nanmean(diff[:,c])) if np.isfinite(diff[:,c]).any() else None}
                for c,j in enumerate(wanted)}}
    measured={}
    for n,rs in cause.items():
        vals=np.asarray([x[2] for x in rs])
        measured[n]={"n":len(rs),"mean_policy_kl_full_to_intervention":float(vals[:,0].mean()),
          "top1_changes":int(vals[:,1].sum()),"paired_mean_historical_nll_delta":float(vals[:,2].mean()),
          "nll_delta_game_ci95":bootstrap(vals[:,2],[x[0] for x in rs]),"mean_tv":float(vals[:,3].mean())}
    rep={"rows":{n:len(data[n]["game"]) for n in p},
         "games":{n:len(set(data[n]["game"])) for n in p},
         "feature_sha256":{n:hashlib.sha256((o.features/(n+".npz")).read_bytes()).hexdigest() for n in p},
         "layers":results,"causal_input_and_token_ablations":measured,
         "full_no_history_squared_distance_root_mean_by_layer":
              {str(l):float(np.mean([v for j,v in delta if j==l])) for l in LAYERS},
         "limits":["Scientific probes on the existing four-player nested cohort, not a fresh final test or a move-policy candidate.",
             "No-history leaves current legal support, context and explicit repetition unchanged but changes both history planes and the learned history-count embedding.",
             "Ring/far swaps use matched no-history state on same board; this may create off-manifold combinations and is not strategy causation.",
             "Fixed pool/projection and equal dimension. Aggregate descriptive, per-target intervals not multiplicity adjusted."]}
    (o.output/"report.json").write_text(json.dumps(rep,indent=2,allow_nan=False)+"\n")
    print({k:v["delta"] for k,v in results.items()},measured,flush=True)
if __name__=="__main__": main()
