"""Offline learned tactical readouts on released development cases only.

No move selection, serving, policy updates or exported fitted parameters.
The referee labels are targets, never inference features.
"""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict, deque
import gzip, hashlib, json, math
from pathlib import Path
import numpy as np
import chess
import torch
from research.v6_independent.foundation_loader import ARMS,load
from research.v6_tactical_dataset.adjudicate import validate

SOURCE="54e04b8b466d8d717f623fead37d443dbc803089"
FOLDS=5
VALUES={1:1,2:3,3:3,4:5,5:9,6:0}

def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def fenkey(b):return " ".join(b.fen().split()[:4])
def hashfold(s):return int(hashlib.sha256(("tal-tactical-learn-v1:"+s).encode()).hexdigest()[:16],16)%FOLDS

class Groups:
    def __init__(self):self.parent={}
    def root(self,k):
        self.parent.setdefault(k,k)
        while self.parent[k]!=k:
            self.parent[k]=self.parent[self.parent[k]];k=self.parent[k]
        return k
    def union(self,a,b):
        a,b=self.root(a),self.root(b)
        if a!=b:self.parent[max(a,b)]=min(a,b)

def targets(v):
    quality=v["quality"]
    out={}
    if quality in ("viable","refuted"):out["viability"]=int(quality=="viable")
    if v["stable_material_loss_h6"] and v["label"] in ("viable_material_risk","refuted_material_risk"):
        if v["label"]=="viable_material_risk" and not v["compensation_h6"]:raise ValueError("inconsistent H6 target")
        out["compensation_h6"]=int(v["compensation_h6"])
    return out

def load_rows(root):
    m=json.loads((root/"manifest.json").read_text())
    if m["role"]!="development" or m["distinct_released_boards"]!=701 or m["distinct_released_ids"]!=710:
        raise ValueError("unexpected frozen data manifest")
    rows=[];g=Groups();boards=set();ids=set()
    for category,info in m["categories"].items():
        count=0
        for name,sha in sorted(info["shard_sha256"].items()):
            p=root/name
            if Path(name).name!=name or digest(p)!=sha:raise ValueError("shard digest mismatch")
            with gzip.open(p,"rt") as f:
                for line in f:
                    r=json.loads(line);_,b=validate(r)
                    if r["split"]!="development" or r["human_annotation_status"]!="not_collected":raise ValueError("unexpected role or human status")
                    meta=r["archival_development"]
                    if meta["known_v2_exposure"] not in ("v2_supervised_train","v2_development_exposed"):raise ValueError("protected original role")
                    if set(r["referee"])!={a["move"] for a in r["alternatives"]}:raise ValueError("candidate label support")
                    key=fenkey(b);group="site:"+str(meta["site_year"])
                    game="game:"+r["game_id"];position="board:"+key
                    g.union(group,game);g.union(game,position)
                    # Group exact long opening-prefix aliases as well.
                    if len(r["history"])>=24:g.union(game,"prefix:"+" ".join(r["history"][:24]))
                    rows.append((r,b,key,game,category));boards.add(key);ids.add(r["id"]);count+=1
        if count!=info["rows"]:raise ValueError("category count mismatch")
    if len(boards)!=701 or len(ids)!=710:raise ValueError("release coverage mismatch")
    # Same board and candidate can appear in more than one shard. A conflicting
    # target is not a negative or a vote: drop that target entirely.
    candidates={};conflicts=set()
    for r,b,key,game,category in rows:
        for alt in r["alternatives"]:
            u=alt["move"];v=r["referee"][u];ys=targets(v)
            if not ys:continue
            move=chess.Move.from_uci(u)
            child=b.copy(stack=True);child.push(move)
            if child.is_game_over(claim_draw=False):continue
            k=(key,u)
            if k not in candidates:
                candidates[k]=dict(board=b,move=move,group=g.root(game),game=r["game_id"],targets={},categories=set())
            dest=candidates[k]
            dest["categories"].add(category)
            for name,y in ys.items():
                if name in dest["targets"] and dest["targets"][name]!=y:conflicts.add((k,name))
                else:dest["targets"][name]=y
    for k,name in conflicts:candidates[k]["targets"].pop(name,None)
    out=[r for r in candidates.values() if r["targets"]]
    return out,{"released_boards":len(boards),"released_ids":len(ids),"candidate_examples":len(out),"conflicting_targets_removed":len(conflicts),"groups":len({r["group"] for r in out})}

def geom(b,side):
    bal=sum(VALUES[p.piece_type]*(1 if p.color==side else -1) for p in b.piece_map().values())
    k=b.king(not side);own=b.king(side)
    if k is None or own is None:raise ValueError("king missing")
    pressure=lambda king,actor:sum(bool(b.attackers_mask(actor,s)) for s in chess.scan_forward(chess.BB_KING_ATTACKS[king]))
    pieces=sum(p.piece_type not in (1,6) for p in b.piece_map().values())
    return [bal/10,pieces/14,pressure(k,side)/8,pressure(own,not side)/8,float(b.is_check()),b.legal_moves.count()/50]

@torch.inference_mode()
def maia_latent(p,b):
    from maia3.dataset import tokenize_board,get_historical_tokens
    root=b.root();hist=deque([tokenize_board(root)],maxlen=p.cfg.history)
    for m in b.move_stack:root.push(m);hist.append(tokenize_board(root))
    tokens=get_historical_tokens(hist,p.cfg,0.,0.,0.,0.).unsqueeze(0)
    captured=[]
    hook=p.net.last_ln.register_forward_hook(lambda _m,_a,o:captured.append(o.detach()))
    try:
        # Child-side conditioning identical to the existing awareness probe.
        _,v,_=p.net(tokens,torch.tensor([2600]),torch.tensor([2600]))
    finally:hook.remove()
    if len(captured)!=1:raise ValueError("Maia latent capture")
    return v[0].softmax(-1).tolist(),captured[0][0].tolist()

@torch.inference_mode()
def dsc_latent(p,b):
    captured=[]
    hook=p.net.model.ln_f.register_forward_hook(lambda _m,_a,o:captured.append(o.detach()))
    try:pred=p.net.predict(b)
    finally:hook.remove()
    if len(captured)!=1 or captured[0].ndim!=3:raise ValueError("DSC latent capture")
    w=pred.wdl
    return [float(w.loss),float(w.draw),float(w.win)],captured[0].mean(dim=1)[0].tolist()

def features(p,arm,r,cache):
    b=r["board"];m=r["move"];side=b.turn
    key=(b.root().fen(),tuple(u.uci() for u in b.move_stack))
    if key not in cache:
        probs=p.raw_probs(b) if arm==ARMS[0] else p.weights(b)
        if set(probs)!={u.uci() for u in b.legal_moves}:raise ValueError("root legal support")
        cache[key]=probs
    rootp=cache[key][m.uci()]
    before=geom(b,side);child=b.copy(stack=True);child.push(m)
    w,h=(maia_latent(p,child) if arm==ARMS[0] else dsc_latent(p,child))
    if len(w)!=3 or abs(sum(w)-1)>1e-4 or any(not math.isfinite(x) or x<0 for x in w):raise ValueError("WDL mass")
    after=geom(child,side)
    baseline=[*before,*after,after[0]-before[0],math.log(max(rootp,1e-37))/10,float(b.is_capture(m)),float(b.gives_check(m)),*w]
    if not all(math.isfinite(x) for x in baseline+h):raise ValueError("nonfinite representation")
    return torch.tensor(baseline,dtype=torch.float64),torch.tensor(h,dtype=torch.float64)

def metrics(scores,labels):
    pos=sum(labels);neg=len(labels)-pos
    if not pos or not neg:return {"n":len(labels),"positive":pos,"auroc":None,"ap":None}
    pairs=sum(float(s>t)+.5*float(s==t) for s,y in zip(scores,labels) if y for t,z in zip(scores,labels) if not z)
    groups=defaultdict(lambda:[0,0])
    for s,y in zip(scores,labels):groups[s][0]+=y;groups[s][1]+=1
    tp=n=0;ap=0.
    for s in sorted(groups,reverse=True):
        a,b=groups[s];tp+=a;n+=b;ap+=a/pos*tp/n
    return {"n":len(labels),"positive":pos,"auroc":pairs/(pos*neg),"ap":ap}

def fit(train,test,task,latent):
    y=torch.tensor([r["targets"][task] for r in train],dtype=torch.float64)
    if int(y.sum())<8 or int((1-y).sum())<8:return None
    get=lambda r:torch.cat((r["base"],r["hidden"])) if latent else r["base"]
    x=torch.stack([get(r) for r in train]);t=torch.stack([get(r) for r in test])
    mu=x.mean(0);sd=x.std(0,unbiased=False).clamp_min(.05)
    x=((x-mu)/sd).clamp(-8,8);t=((t-mu)/sd).clamp(-8,8)
    w=torch.zeros(x.shape[1],dtype=torch.float64,requires_grad=True);c=torch.zeros((),dtype=torch.float64,requires_grad=True)
    wt=torch.where(y>0,.5/y.sum(),.5/(1-y).sum())
    opt=torch.optim.LBFGS([w,c],max_iter=60,line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        loss=(torch.nn.functional.binary_cross_entropy_with_logits(x@w+c,y,reduction="none")*wt).sum()+.10*w.square().sum()
        loss.backward();return loss
    opt.step(closure)
    return (t@w+c).detach().tolist()

def compare(rows,task):
    rows=[r for r in rows if task in r["targets"]]
    fold_reports=[];all_labels=[];all_scores={"baseline":[],"latent":[]}
    subgroup=defaultdict(lambda:{"labels":[],"baseline":[],"latent":[]})
    for f in range(FOLDS):
        tr=[r for r in rows if hashfold(r["group"])!=f];te=[r for r in rows if hashfold(r["group"])==f]
        item={"fold":f,"train":len(tr),"test":len(te),"test_positive":sum(r["targets"][task] for r in te),"train_groups":len({r["group"] for r in tr}),"test_groups":len({r["group"] for r in te})}
        if not te or not tr:
            item["status"]="insufficient";fold_reports.append(item);continue
        a=fit(tr,te,task,False);b=fit(tr,te,task,True)
        if a is None or b is None:
            item["status"]="insufficient";fold_reports.append(item);continue
        y=[r["targets"][task] for r in te]
        item.update(status="scored",baseline=metrics(a,y),latent=metrics(b,y))
        all_labels.extend(y);all_scores["baseline"].extend(a);all_scores["latent"].extend(b)
        for r,z,s,t in zip(te,y,a,b,strict=True):
            for tag in r["categories"]:
                sub=subgroup[tag];sub["labels"].append(z);sub["baseline"].append(s);sub["latent"].append(t)
        fold_reports.append(item)
    return {"eligible_candidates":len(rows),"groups":len({r["group"] for r in rows}),"positive":sum(r["targets"][task] for r in rows),
            "folds":fold_reports,"pooled":{k:metrics(v,all_labels) for k,v in all_scores.items()},
            "by_category":{k:{m:metrics(v[m],v["labels"]) for m in ("baseline","latent")} for k,v in subgroup.items()},
            "support_gate":len(fold_reports)==FOLDS and all(f["status"]=="scored" for f in fold_reports) and sum(all_labels)>=30 and len(all_labels)-sum(all_labels)>=30}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("--arm",choices=ARMS,required=True)
    for k in ("data","checkpoint","out"):q.add_argument("--"+k,type=Path,required=True)
    q.add_argument("--adapter",type=Path)
    a=q.parse_args()
    rows,manifest=load_rows(a.data)
    p=load(a.checkpoint,a.arm,adapter_path=a.adapter)
    cache={}
    for i,r in enumerate(rows):
        r["base"],r["hidden"]=features(p,a.arm,r,cache)
        if (i+1)%100==0:print("extracted",a.arm,i+1,len(rows),flush=True)
    report={"scope":"offline tactical readout; no playing policy","arm":a.arm,"source_commit":SOURCE,
            "coverage":manifest,"tasks":{t:compare(rows,t) for t in ("viability","compensation_h6")},
            "limitations":["Development exposure, not independent validation or human Elo.",
                           "Hard negatives were scouted with Maia; category comparison is not architecture-neutral.",
                           "Engine adjudications are bounded retrospective labels, not human tactical judgments.",
                           "Fold grouping joins game, site/year, exact board and first 24 plies; pooled cross-fitted scores are descriptive.",
                           "Compensation labels only assess a six-ply finite horizon; no uncertainty relabeled.",
                           "No trained head, individual scores, moves or runtime policy exported."]}
    with a.out.open("x") as f:json.dump(report,f,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":main()
