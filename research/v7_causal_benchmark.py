"""Reproducible, offline game-disjoint Tal style benchmark. No server changes."""
import argparse
import hashlib
import json
from pathlib import Path
import random

import numpy as np
import torch

from research import v6_historical_calibration as v6, v7_historical_memory as old
from research.unseen_benchmark import read_games, key, fingerprint, overlap
from research.v7_causal_history import collect

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path else None

def write(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")

def split(root):
    prior = list(read_games(root / "train.pgn"))
    screen = list(read_games(root / "dev.pgn"))
    groups = {"train": prior[:192], "dev": prior[192:224], "screen": screen}
    keys = [key(g) for g in prior + screen]
    if len(prior)!=320 or len(screen)!=48 or len(set(keys))!=len(keys) or overlap(keys[:320],keys[320:]):
        raise ValueError("unexpected completed-game split or overlap")
    manifest = json.loads((root / "manifest.json").read_text())
    for name, games in [("train",prior), ("dev",screen)]:
        if manifest[name+"_fingerprint"] != fingerprint([key(g) for g in games]):
            raise ValueError("PGN fingerprint mismatch")
    return groups

def collect_shard(args):
    from server import FrozenPolicy
    games = split(args.data)[args.partition]
    ref = FrozenPolicy(args.assets, args.threads)
    for i, rows in zip(range(args.index,len(games),args.shards),
                       collect(games[args.index::args.shards],ref,args.batch),strict=True):
        for row in rows:
            row["game"]=i
        prefix=args.cache / f"{args.partition}-{i:03d}"
        tmp=prefix.with_suffix(".tmp")
        torch.save({"rows":rows,"game":fingerprint([key(games[i])]),"schema":1},tmp)
        tmp.replace(prefix.with_suffix(".pt"))
        print(args.partition,i,len(rows),flush=True)

def load_v6_adapter(ref, source):
    expected="9115e11b58b89772cfade96b4a86444ee541c64c81fe804a0b248db5217b8774"
    if hashlib.sha256(source.read_bytes()).hexdigest()!=expected:
        raise ValueError("published v6 adapter hash mismatch")
    from research.v6_internal import LoRA, restore
    net=ref.model.model
    ck=torch.load(source,map_location="cpu",weights_only=True)
    net.requires_grad_(False)
    depth,rank=ck["depth"],ck["rank"]
    if (depth,rank)!=(8,8):
        raise ValueError("unexpected published v6 adapter shape")
    for block in net.blocks[-depth:]:
        for name in ("qkv","proj","fc1","fc2"):
            setattr(block,name,LoRA(getattr(block,name),rank))
    if set(ck["lora"])!={name for name,p in net.named_parameters() if p.requires_grad}:
        raise ValueError("unexpected published v6 adapter parameters")
    restore(net,ck["lora"])
    net.eval()

def collect_v6_shard(args):
    from server import FrozenPolicy
    from chessds_dsc.predictor import PositionInput
    from research.unseen_benchmark import side_for, ranked
    corpus=split(args.data)
    games=corpus[args.partition]
    ref=FrozenPolicy(args.assets,args.threads)
    ck=torch.load(args.v6_internal, map_location="cpu",weights_only=True)
    if ck["train_fingerprint"]!=fingerprint([key(g) for g in corpus["train"]]):
        raise ValueError("published v6 training split mismatch")
    load_v6_adapter(ref,args.v6_internal)
    for i in range(args.index,len(games),args.shards):
        game=games[i]
        board=game.board()
        side=side_for(game,"Tal")
        items=[]
        for move in game.mainline_moves():
            if board.turn==side:
                items.append(board.copy(stack=True))
            board.push(move)
        result=[]
        for start in range(0,len(items),args.batch):
            boards=items[start:start+args.batch]
            for b,p in zip(boards,ref.model.predict_batch([PositionInput(x) for x in boards]),strict=True):
                _, pr=ranked(ref,b,p)
                legal=sorted(x.uci() for x in b.legal_moves)
                if set(legal)!=set(pr):
                    raise ValueError("v6 did not score every legal move")
                result.append(torch.tensor([max(pr[u],1e-12) for u in legal]).log())
        if len(result)!=len(items):
            raise ValueError("v6 cache length mismatch")
        prefix=args.cache/f"v6-{args.partition}-{i:03d}"
        torch.save({"scores":result,"game":fingerprint([key(game)]),
            "checkpoint":hashlib.sha256(args.v6_internal.read_bytes()).hexdigest()},prefix.with_suffix(".tmp"))
        prefix.with_suffix(".tmp").replace(prefix.with_suffix(".pt"))
        print("v6",args.partition,i,len(result),flush=True)

def read_cache_game(path,name,i,game):
    item=torch.load(path/f"{name}-{i:03d}.pt",weights_only=True,map_location="cpu")
    if item["game"]!=fingerprint([key(game)]) or item["schema"]!=1:
        raise ValueError("cache mismatch")
    return item["rows"]

def bind_v6(groups,games,args,name):
    digest=hashlib.sha256(args.v6_internal.read_bytes()).hexdigest()
    for i,(group,game) in enumerate(zip(groups,games,strict=True)):
        obj=torch.load(args.cache/f"v6-{name}-{i:03d}.pt",weights_only=True,map_location="cpu")
        if obj["game"]!=fingerprint([key(game)]) or obj["checkpoint"]!=digest:
            raise ValueError("v6 alignment or provenance mismatch")
        for r,z in zip(group,obj["scores"],strict=True):
            r["v6_internal_z"]=z

def read_cache(path, name, games):
    return [read_cache_game(path,name,i,g) for i,g in enumerate(games)]

def rows_metrics(groups, score, seen):
    names=["all","post_opening","novel_post_opening","middlegame","endgame",
           "in_check","quiet_preparation","sustained_deficit","behind_material",
           "three_late","five_late","three_novel_late","five_novel_late"]
    out={n:[] for n in names}
    motifs={n:np.zeros((len(groups),6),dtype=np.float64) for n in v6.NAMES}
    each=np.zeros((len(groups),6),dtype=np.float64)
    for gi,g in enumerate(groups):
        vals={n:[0.,0.,0.] for n in names}
        history=[]
        for r in g:
            logits=score(r)
            if logits.shape!=r["z"].shape or not logits.isfinite().all():
                raise ValueError("invalid candidate scores")
            lp=logits.log_softmax(0)
            pred=int(logits.argmax())
            hit=int(pred==r["y"]); nll=-float(lp[r["y"]])
            bp=int(r["z"].argmax())
            top3=int(r["y"] in torch.argsort(logits,descending=True,stable=True)[:3])
            tv=float((lp.exp()-r["z"].softmax(0)).abs().sum()/2)
            each[gi]+=[1,top3,int(pred!=bp),int(hit and bp!=r["y"]),
                       int(not hit and bp==r["y"]),tv]
            late=r["phase"]!="opening"
            novel=r["fen_key"] not in seen
            history.append((r["ply"],late,novel,hit))
            buckets=["all",r["phase"]]
            if late: buckets.append("post_opening")
            if late and novel: buckets.append("novel_post_opening")
            if r["forced"]: buckets.append("in_check")
            if r["quiet"]: buckets.append("quiet_preparation")
            if r["deficit"]: buckets.append("sustained_deficit")
            if r["material"]<=-2: buckets.append("behind_material")
            for n in buckets:
                if n in vals:
                    vals[n][0]+=hit; vals[n][1]+=nll; vals[n][2]+=1
            expected=lp.exp()@r["f"]
            if late:
                for i,n in enumerate(v6.NAMES):
                    if r["mask"][i]:
                        actual=float(r["f"][r["y"],i]); selected=float(r["f"][pred,i])
                        motifs[n][gi]+= [1,actual,selected,float(expected[i]),selected*(1-actual),selected*actual]
        for k, label in [(3,"three"),(5,"five")]:
            for i in range(len(history)-k+1):
                w=history[i:i+k]
                if all(t[1] for t in w) and all(b[0]==a[0]+2 for a,b in zip(w,w[1:])):
                    hit=int(all(t[3] for t in w))
                    vals[label+"_late"][0]+=hit; vals[label+"_late"][2]+=1
                    if all(t[2] for t in w):
                        vals[label+"_novel_late"][0]+=hit; vals[label+"_novel_late"][2]+=1
        for n in names: out[n].append(vals[n])
    return {n:np.asarray(parts) for n,parts in out.items()},motifs,each

def ratio(a,b):
    return float(a/b) if b else None

def paired(a,b,ids):
    aa=a[ids].sum(1);bb=b[ids].sum(1)
    ok=(aa[:,1]>0)&(bb[:,1]>0)
    if ok.sum()<len(ids)*.8:
        return None
    d=aa[ok,0]/aa[ok,1]-bb[ok,0]/bb[ok,1]
    return np.quantile(d,[.025,.975]).tolist()

def report(groups, policies, seen):
    ids=np.random.default_rng(83).integers(len(groups),size=(3000,len(groups)))
    calculated={n:rows_metrics(groups,p,seen) for n,p in policies.items()}
    result={}
    for name,(stats,motifs,each) in calculated.items():
        comp={}
        for bucket, arr in stats.items():
            hits, loss, denom=arr.sum(0)
            sequence=bucket.startswith(("three","five"))
            loc={"count":int(denom),"games":int((arr[:,2]>0).sum()),"hits":int(hits),"accuracy":ratio(hits,denom)}
            if not sequence: loc["nll"]=ratio(loss,denom)
            for baseline in ("foundation","v6_serving","v6_calibration","v6_internal"):
                if baseline not in calculated or name==baseline: continue
                base=calculated[baseline][0][bucket]
                if not np.array_equal(arr[:,2],base[:,2]): raise ValueError("unmatched rows")
                loc["vs_"+baseline]={"accuracy_ci95":paired(arr[:,[0,2]],base[:,[0,2]],ids)}
                if not sequence: loc["vs_"+baseline]["nll_ci95"]=paired(arr[:,[1,2]],base[:,[1,2]],ids)
            if name.startswith("history"):
                for matched in ("position","shuffled"):
                    if matched not in calculated: continue
                    base=calculated[matched][0][bucket]
                    loc["vs_"+matched]={"accuracy_ci95":paired(arr[:,[0,2]],base[:,[0,2]],ids)}
                    if not sequence: loc["vs_"+matched]["nll_ci95"]=paired(arr[:,[1,2]],base[:,[1,2]],ids)
            comp[bucket]=loc
        for n,mat in motifs.items():
            opp,actual,selected,expect,fp,tp=mat.sum(0)
            d={"opportunities":int(opp),"actual":int(actual),"top1":int(selected),
                "mean_policy_rate":ratio(expect,opp),"false_positives":int(fp),"true_positives":int(tp),
                "false_positive_rate":ratio(fp,opp-actual),"recall":ratio(tp,actual)}
            b=calculated["foundation"][1][n]
            d["false_positive_delta_ci95"]=paired(np.column_stack((mat[:,4],mat[:,0]-mat[:,1])),
                                                  np.column_stack((b[:,4],b[:,0]-b[:,1])),ids)
            comp["motif_"+n]=d
        n,top3,changed,gained,lost,tv=each.sum(0)
        comp["distribution"]={"top3":ratio(top3,n),"changed_top1":int(changed),
            "corrected_picks":int(gained),"lost_correct_picks":int(lost),
            "mean_total_variation":ratio(tv,n)}
        result[name]=comp
    return result

def score(args):
    from research.v7_causal_candidate import fit_candidate
    corpus=split(args.data)
    train=read_cache(args.cache,"train",corpus["train"])
    dev=read_cache(args.cache,"dev",corpus["dev"])
    seen={r["fen_key"] for g in train for r in g}
    modeldir=args.output/"candidates"; modeldir.mkdir(parents=True,exist_ok=False)
    policies={"foundation":lambda r:r["z"],"v6_serving":lambda r:r["z"]}
    if args.v6_internal:
        bind_v6(dev,corpus["dev"],args,"dev")
        policies["v6_internal"]=lambda r:r["v6_internal_z"]
    mem=old.HistoricalMemory(train)
    def retrieval(r,s):
        return r["z"]+mem.correction(r,s)
    v7dev=old.augment(dev,mem)
    ref=v6.metrics(None,v7dev)
    options=[]
    for s in (0.,.25,.5,1.,2.):
        x=v6.metrics(old.Correction(s),v7dev)
        refa=ref["buckets"]["all"]; a=x["buckets"]["all"]
        if a["top1"]>=refa["top1"]-.005 and a["nll"]<=refa["nll"]+.01:
            options.append((a["nll"]+2*x["conditional_rate_mae"],s))
    retrieval_s=min(options)[1]
    policies["v7_position_retrieval"]=lambda r:retrieval(r,retrieval_s)
    if args.v6_calibration:
        oc=torch.load(args.v6_calibration,weights_only=True,map_location="cpu")
        if tuple(oc["names"])!=v6.NAMES or oc["train_fingerprint"]!=fingerprint([key(g) for g in corpus["train"]]):
            raise ValueError("unexpected v6 calibration artifact")
        cal=v6.Calibration();cal.load_state_dict(oc["state"],strict=True);cal.eval()
        policies["v6_calibration"]=lambda r:cal(r)
    else:
        fitted=[]
        for w in (0.,1.,4.):
            state, dev_result=v6.train(train,dev,w,5)
            metrics=dev_result["development"]
            fitted.append((metrics["buckets"]["all"]["nll"]+2*metrics["conditional_rate_mae"],w,state))
        _, w,state=min(fitted,key=lambda x:(x[0],x[1]))
        cal=v6.Calibration();cal.load_state_dict(state,strict=True);cal.eval()
        policies["v6_calibration"]=lambda r:cal(r)
        write(args.output/"v6_calibration_reproduction.json",{"selected_weight":w,"epochs":5,"source":"same training and dev games, batched foundation probabilities"})
    for name,mode,keep,pair in (("position","position",27,0.),("history","history",27,0.),
                                ("shuffled","shuffled",27,0.),("history_4","history",9,0.),
                                ("history_8","history",18,0.),("history_pairs","history",27,.25)):
        def cut(r,n=keep):
            if n==27: return r
            return dict(r,hist=torch.cat((r["hist"][:n],torch.zeros(27-n))))
        variants=[]
        for ridge in (.04,.15):
            candidate=fit_candidate([[cut(r) for r in g] for g in train],
                                    mode=mode,ridge=ridge,cap=.5,steps=32,pair_weight=pair)
            x=v6.metrics(lambda r:candidate(cut(r)),dev)
            a=x["buckets"]["all"]
            variants.append((a["nll"],ridge,candidate,a["top1"]))
        eligible=[v for v in variants if v[3]>=ref["buckets"]["all"]["top1"]-.005]
        chosen=min(eligible or variants,key=lambda x:x[0])
        policies[name]=lambda r,c=chosen[2],transform=cut:c(transform(r))
        chosen[2].save(modeldir/f"{name}.model.json")
        write(modeldir/f"{name}.json",{"eligible":bool(eligible),"ridge":chosen[1],
              "history_dims":keep,"logit_cap":.5,"fit_steps":32,"pair_weight":pair,
              "development":[{"nll":v[0],"ridge":v[1],"top1":v[3]} for v in variants]})
    with torch.no_grad(): 
        write(args.output/"development.json",report(dev,policies,seen))
    checkpoint_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in modeldir.glob("*.model.json")}
    write(args.output/"freeze.json",{"hashes":checkpoint_hashes,"v7_prior_strength":retrieval_s,
        "split_fingerprints":{k:fingerprint([key(g) for g in gms]) for k,gms in corpus.items()},
        "screen_games":len(corpus["screen"]), "bootstrap_reps":3000, "seed":83,
        "bench_manifest":json.loads((args.data/"manifest.json").read_text()),
        "inputs":{"v6_calibration_sha256":digest(args.v6_calibration),
                  "v6_internal_sha256":digest(args.v6_internal)}})
    screen=read_cache(args.cache,"screen",corpus["screen"])
    if args.v6_internal: bind_v6(screen,corpus["screen"],args,"screen")
    with torch.no_grad(): write(args.output/"screen.json",report(screen,policies,seen))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("collect","collect-v6","score"))
    for name in ("data","cache","output"): p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--assets",type=Path)
    p.add_argument("--v6-calibration",type=Path)
    p.add_argument("--v6-internal",type=Path)
    p.add_argument("--partition",choices=("train","dev","screen"))
    p.add_argument("--shards",type=int,default=1)
    p.add_argument("--index",type=int,default=0)
    p.add_argument("--threads",type=int,default=2)
    p.add_argument("--batch",type=int,default=8)
    a=p.parse_args()
    if a.action in ("collect","collect-v6"):
        if not a.assets or not a.partition or not 0<=a.index<a.shards: p.error("missing collect arguments")
        a.cache.mkdir(parents=True,exist_ok=True)
        if a.action=="collect": collect_shard(a)
        elif a.v6_internal: collect_v6_shard(a)
        else: p.error("--v6-internal is required")
    else:
        torch.set_num_threads(a.threads)
        score(a)

if __name__=="__main__":
    main()
