"""Benchmark coach-free player preference models on completed historical games."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import random

import chess
import numpy as np
import torch

from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for
from research.v7_causal_benchmark import rows_metrics, paired
from research.v6_compensation_audit import candidates
from research.v7_causal_candidate import Candidate
from research.v7_causal_history import snapshot
from research.v7_preference_features import preference_row
from research.v7_preference_expert import fit_model, PreferenceExpert
from research.v7_preference_labels import VerifiedPreferences

PARTS=("fit","dev","screen")

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def write(path,data):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
    temp.replace(path)

def split(data):
    main=list(read_games(data/"pilot/train.pgn"));sc=list(read_games(data/"pilot/dev.pgn"))
    keys=[key(g) for g in main+sc]
    if len(main)!=416 or len(sc)!=48 or len(set(keys))!=464 or overlap(keys[:416],keys[416:]):
        raise ValueError("unexpected historical split")
    actual={"fit":dict(enumerate(main[:192])),"dev":dict(enumerate(main[192:224],192)),
            "screen":dict(enumerate(sc,416))}
    m=json.loads((data/"manifest.json").read_text())
    for n,g in actual.items():
        if fingerprint([key(x) for x in g.values()])!=m["parts"][n]["fingerprint"]:
            raise ValueError("fingerprint mismatch")
    return actual

def records(data,part):
    path=data/(part+".jsonl")
    marker=json.loads((data/(part+".done.json")).read_text())
    groups=defaultdict(dict)
    for line in path.read_text().splitlines():
        r=json.loads(line); gi=int(r["game_index"]); ply=int(r["ply"])
        if ply in groups[gi]: raise ValueError("duplicate logits")
        groups[gi][ply]=r
    if sum(map(len,groups.values()))!=marker["positions"] or digest(path)!=marker["sha256"]:
        raise ValueError("cache digest mismatch")
    return groups

def extract(game,gi,rows,prior,coach=None,coach_ids=None,broad=False):
    board=game.board(); tal=side_for(game,"Tal")
    history={True:[],False:[]}
    realized={r["ply"]:r for _,_,r in candidates(game)}
    ident=hashlib.sha256(" ".join(key(game)).encode()).hexdigest()
    outputs=[]
    for ply,m in enumerate(game.mainline_moves()):
        for c in chess.COLORS:history[c].append(snapshot(board,c))
        if ply in rows:
            e=rows[ply]; actor=board.turn
            legal,r=preference_row(board,actor,history[actor])
            if not (e["game_id"]==ident and legal==e["moves"] and e["actual"]==m.uci()
                and board.fen()==e["fen"] and bool(e["player"])==(actor==tal)):
                raise ValueError("legal replay alignment")
            z=torch.tensor(e["foundation_logits"],dtype=torch.float32)
            v=torch.tensor(e["v6_logits"],dtype=torch.float32)
            if not (z.isfinite().all() and v.isfinite().all() and z.shape==v.shape and len(z)==len(legal)):
                raise ValueError("illegal native scores")
            data=realized.get(ply,{}) if actor==tal else {}
            r.update(z=z,v6_z=v,y=legal.index(m.uci()),player=actor==tal,game=gi,ply=ply,
                     pair_id=e.get("pair_id"),quiet=bool(data.get("quiet_preparation")),
                     deficit=bool(data.get("deficit")))
            r["old_v7_z"]=prior(r)
            r["vetted_pairs"]=[]
            if coach and coach_ids and (gi,ply) in coach_ids:
                r["vetted_pairs"],r["verified"]=coach.coach(board,legal,r,broad=broad)
            outputs.append(r)
        board.push(m)
    if len(outputs)!=len(rows): raise ValueError("missing historical row")
    return outputs

def selected_for_coach(groups,broad=False):
    # At most one eligible, unforced Tal decision per fit game; fixed seed.
    rng=random.Random(741)
    picks=[]
    for gi,g in sorted(groups.items()):
        ok=[p for p,x in g.items() if p>=30 and x["player"] and not x["move_is_forced"]]
        if ok:picks.extend((gi,p) for p in rng.sample(sorted(ok),min(len(ok),2 if broad else 1)))
    rng.shuffle(picks)
    return set(picks[:200 if broad else 96])

def collect(a):
    data=a.data; maps=split(data); games=maps[a.partition]
    rr=records(data,a.partition)
    if not set(rr)<=set(games): raise ValueError("out-of-partition record")
    if a.partition=="screen" and set(rr)!=set(games): raise ValueError("screen split incomplete")
    a.cache.mkdir(parents=True,exist_ok=True)
    prior=Candidate.load(a.prior)
    ids=sorted(rr)[a.index::a.shards]
    if a.partition=="fit":
        if not a.stockfish:raise ValueError("fit requires pinned coach")
        coach_ids=selected_for_coach(rr,a.broader_coach)
    else:coach_ids=set()
    from contextlib import ExitStack
    with ExitStack() as stack:
        coach=stack.enter_context(VerifiedPreferences(a.stockfish)) if coach_ids else None
        for i in ids:
            loc=a.cache/f"{a.partition}-{i:03d}.pt"
            if loc.exists():continue
            g=games[i]; rows=extract(g,i,rr[i],prior,coach,coach_ids,broad=a.broader_coach)
            if a.partition=="screen" and sum(r["player"] for r in rows)!=sum(1 for _ in tal_turns(g)):
                raise ValueError("missing full screen Tal history")
            tmp=loc.with_suffix(".tmp")
            torch.save({"rows":rows,"game":fingerprint([key(g)]),"schema":1},tmp)
            tmp.replace(loc)
            print(a.partition,i,len(rows),sum(len(r["vetted_pairs"]) for r in rows),flush=True)

def tal_turns(game):
    b=game.board();c=side_for(game,"Tal")
    for ply,m in enumerate(game.mainline_moves()):
        if b.turn==c:yield ply
        b.push(m)

def load(a,part,games):
    rr=records(a.data,part);out=[]
    use_cache=a.fit_cache if part=="fit" and a.fit_cache is not None else a.cache
    for i,rs in sorted(rr.items()):
        f=torch.load(use_cache/f"{part}-{i:03d}.pt",weights_only=True,map_location="cpu")
        if f["game"]!=fingerprint([key(games[i])]) or f["schema"]!=1 or sorted(r["ply"] for r in f["rows"])!=sorted(rs):
            raise ValueError("preference cache mismatch")
        out.append(f["rows"])
    return out

def shuffled(groups):
    rng=random.Random(2718)
    swaps={p:rng.random()<.5 for p in sorted({r["pair_id"] for g in groups for r in g if r["pair_id"]})}
    return [[dict(r,player=(not r["player"] if swaps.get(r["pair_id"]) else r["player"]),
                    vetted_pairs=[]) for r in g] for g in groups]

def controls():
    return {"foundation":lambda r:r["z"],"v6_internal":lambda r:r["v6_z"],"v7_prior":lambda r:r["old_v7_z"]}

def compare(groups,policies,seen):
    ids=np.random.default_rng(83).integers(len(groups),size=(3000,len(groups)))
    stat={n:rows_metrics(groups,p,seen) for n,p in policies.items()}
    out={}
    for n,(buckets,motifs,dist) in stat.items():
        by={}
        for k,r in buckets.items():
            hits,loss,N=r.sum(0);seq=k.startswith(("three","five"))
            elem={"hits":int(hits),"n":int(N),"exact":float(hits/N) if N else None,
                  "nll":None if seq or not N else float(loss/N)}
            for q in ("foundation","v6_internal","v7_prior"):
                if q==n:continue
                base=stat[q][0][k]
                elem["vs_"+q]={"accuracy_ci95":paired(r[:,[0,2]],base[:,[0,2]],ids),
                    "nll_ci95":None if seq else paired(r[:,[1,2]],base[:,[1,2]],ids)}
            by[k]=elem
        for k,a in motifs.items():
            opp,actual,chosen,expect,fp,tp=a.sum(0)
            by["motif_"+k]={"opportunities":int(opp),"actual":int(actual),
                "false_positives":int(fp),"true_positives":int(tp),"chosen":int(chosen)}
        n0,top3,changed,gained,lost,tv=dist.sum(0)
        by["distribution"]={"top3":float(top3/n0),"changed_top1":int(changed),
            "corrected_picks":int(gained),"lost_correct_picks":int(lost),"mean_tv":float(tv/n0)}
        out[n]=by
    return out

def roles(gs,expert):
    pairs={}
    for g in gs:
        for r in g:
            if r["pair_id"] is None:continue
            head0=expert.posterior(r,player=False)["expert"]
            head1=expert.posterior(r,player=True)["expert"]
            y=r["y"]; z=float(head1[y].clamp_min(1e-40).log()-head0[y].clamp_min(1e-40).log())
            pairs.setdefault(r["pair_id"], {})[r["player"]]=(z,r["game"])
    comparable=[(row[True][0]-row[False][0],row[True][1]) for row in pairs.values() if len(row)==2]
    if not comparable:return {}
    boot=defaultdict(list)
    for m,game in comparable:boot[game].append(m)
    sums=np.array([[sum(m>0 for m in g),sum(g),len(g)] for g in boot.values()])
    ids=np.random.default_rng(197).integers(len(sums),size=(3000,len(sums)))
    a=sums[ids].sum(1)
    return dict(pairs=len(comparable),games=len(boot),
       pair_for_correct_heads=float(sums.sum(0)[0]/len(comparable)),
       correct_head_ci95=np.quantile(a[:,0]/a[:,2],[.025,.975]).tolist(),
       mean_log_preference=float(sums.sum(0)[1]/len(comparable)),
       delta_ci95=np.quantile(a[:,1]/a[:,2],[.025,.975]).tolist())

def fit(a):
    games=split(a.data)
    tr=load(a,"fit",games["fit"]); dv=load(a,"dev",games["dev"])
    a.output.mkdir(parents=True,exist_ok=False)
    pp=controls(); modelstats={}
    for name in ("tal","contrastive","vetted","shuffled"):
        uses=shuffled(tr) if name=="shuffled" else tr
        model=fit_model(uses,mode="tal" if name=="tal" else "contrastive",
                        pair_weight=.10 if name=="vetted" else 0.)
        h=model.save(a.output/(name+".json"))
        pp[name]=model
        modelstats[name]=dict(hash=h,alpha=model.alpha,settings=model.calibration)
    # Locked diagnostic only: expose what a small nonzero mixture does even
    # when the train-only calibrated gate correctly abstains.
    p=PreferenceExpert.load(a.output/"vetted.json")
    p.alpha=.10
    h=p.save(a.output/"vetted_fixed10_diagnostic.json")
    pp["vetted_fixed10_diagnostic"]=p
    modelstats["vetted_fixed10_diagnostic"]=dict(hash=h,alpha=p.alpha,
                                                  settings=p.calibration,diagnostic=True)
    seen={r["fen_key"] for g in tr for r in g if r["player"]}
    dev=compare([[r for r in g if r["player"]] for g in dv],pp,seen)
    write(a.output/"dev.json",dev)
    choice=min(("tal","contrastive","vetted"),key=lambda n:(dev[n]["all"]["nll"],n!="vetted",n))
    trflat=[r for g in tr for r in g]
    verified=[r for r in trflat if r.get("verified") and "choices" in r["verified"]]
    report={"models":modelstats,"rollout_choice":choice,
      "fit_games":len(tr),"fit_tal":sum(r["player"] for r in trflat),
      "fit_opponent":sum(not r["player"] for r in trflat),"fit_coach_boards":len(verified),
      "fit_coach_moves":sum(len(r["verified"]["choices"]) for r in verified),
      "fit_vetted_pairs":sum(len(r["vetted_pairs"]) for r in trflat),
      "fit_pair_categories":dict(Counter(cat for r in verified for cat in r["verified"]["labels"].values())),
      "fit_logits_sha256":digest(a.data/"fit.jsonl"),"dev_logits_sha256":digest(a.data/"dev.jsonl"),
      "prior_sha256":digest(a.prior)}
    write(a.output/"freeze.json",report)
    print(json.dumps(report),flush=True)

def score(a):
    games=split(a.data)
    freeze=json.loads((a.output/"freeze.json").read_text())
    if freeze["fit_logits_sha256"]!=digest(a.data/"fit.jsonl") or freeze["dev_logits_sha256"]!=digest(a.data/"dev.jsonl") or freeze["prior_sha256"]!=digest(a.prior):
        raise ValueError("frozen input mismatch")
    gs=load(a,"screen",games["screen"]);tr=load(a,"fit",games["fit"])
    seen={r["fen_key"] for g in tr for r in g if r["player"]}
    pp=controls(); heads={}
    for k,obj in freeze["models"].items():
        p=a.output/(k+".json")
        if digest(p)!=obj["hash"]:raise ValueError("candidate SHA mismatch")
        pp[k]=PreferenceExpert.load(p);heads[k]=pp[k]
    # The unblended expert is a diagnostic only, never used for rollout or selection.
    pp["contrastive_unblended_diagnostic"]=lambda r:heads["contrastive"].posterior(r)["expert"].clamp_min(1e-40).log()
    with torch.no_grad(): out=compare([[r for r in g if r["player"]] for g in gs],pp,seen)
    activation={}
    for n,model in heads.items():
        values=[model.posterior(r) for g in gs for r in g if r["player"]]
        activ=[v["gate"] for v in values]
        activation[n]={"support_eligible":sum(v["support"]>0 for v in values),
            "positive_gate":sum(v>0 for v in activ),"mean_gate":float(np.mean(activ)),
            "max_gate":max(activ)}
    write(a.output/"screen.json",dict(games=len(gs),tal_metrics=out,activation=activation,
        role_discrimination={k:roles(gs,p) for k,p in heads.items() if k!="tal"},
        screen_logits_sha256=digest(a.data/"screen.jsonl")))

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("command",choices=("collect","fit","score"))
    for n in ("data","cache","output","prior"):q.add_argument("--"+n,type=Path,required=True)
    q.add_argument("--stockfish",type=Path)
    q.add_argument("--fit-cache",type=Path)
    q.add_argument("--broader-coach",action="store_true")
    q.add_argument("--partition",choices=PARTS)
    q.add_argument("--shards",type=int,default=1);q.add_argument("--index",type=int,default=0)
    a=q.parse_args();torch.set_num_threads(1)
    if a.command=="collect":
        if not a.partition or not 0<=a.index<a.shards:q.error("invalid shard arguments")
        collect(a)
    elif a.command=="fit":fit(a)
    else:score(a)
if __name__=="__main__":main()
