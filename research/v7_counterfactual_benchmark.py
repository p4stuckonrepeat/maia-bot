"""Fit and test offline counterfactual reranking on completed legal PGNs only."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import chess
import numpy as np
import torch

from research.unseen_benchmark import key, read_games, side_for, fingerprint, overlap
from research.v6_compensation_audit import candidates
from research.v7_causal_history import causal_row, snapshot
from research.v7_causal_candidate import Candidate
from research.v7_causal_benchmark import rows_metrics, paired
from research.v7_counterfactual_features import CounterfactualEngine

PARTS=("fit","dev","screen")

def write(path,data):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
    temp.replace(path)

def verified_split(data):
    earlier=list(read_games(data/"pilot"/"train.pgn"))
    screen=list(read_games(data/"pilot"/"dev.pgn"))
    if len(earlier)!=368 or len(screen)!=48:
        raise ValueError("unexpected historical split size")
    ordered=[key(g) for g in earlier+screen]
    if len(set(ordered))!=len(ordered) or overlap(ordered[:368],ordered[368:]):
        raise ValueError("overlapping or truncated game")
    manifest=json.loads((data/"pilot"/"manifest.json").read_text())
    for name,games in (("train",earlier),("dev",screen)):
        if manifest[name+"_fingerprint"]!=fingerprint([key(g) for g in games]):
            raise ValueError("PGN fingerprint mismatch")
    return {"fit":dict(enumerate(earlier[:192])),
            "dev":dict(enumerate(earlier[192:224],192)),
            "screen":dict(enumerate(screen,368))}

def records(path):
    groups=defaultdict(dict)
    for line in path.read_text().splitlines():
        r=json.loads(line)
        g=int(r["game_index"]); p=int(r["ply"])
        if p in groups[g] or p<0:
            raise ValueError("duplicate or invalid position row")
        groups[g][p]=r
    return dict(groups)

def matched_rows(game,gid,by_ply,coach,pairs):
    board=game.board()
    side=side_for(game,"Tal")
    states=[]
    tags={r["ply"]:r for _,_,r in candidates(game)}
    identity=hashlib.sha256(" ".join(key(game)).encode()).hexdigest()
    moves=list(game.mainline_moves())
    seen=[]
    for ply,m in enumerate(moves):
        states.append(snapshot(board,side))
        if ply in by_ply:
            d=by_ply[ply]
            legal,r=causal_row(board,side,states)
            if (board.turn!=side or d["game_id"]!=identity or d["moves"]!=legal or
                board.fen()!=d["fen"] or m.uci()!=d["actual"]):
                raise ValueError(f"{gid}:{ply} scoring alignment mismatch")
            raw=torch.tensor(d["foundation_logits"],dtype=torch.float32)
            z=torch.tensor(d["v6_logits"],dtype=torch.float32)
            if not (len(raw)==len(z)==len(legal) and raw.isfinite().all() and z.isfinite().all()):
                raise ValueError("frozen policies must supply finite scores for identical legal moves")
            tag=tags.get(ply,{})
            r.update(z=z,foundation_z=raw,y=legal.index(m.uci()),game=gid,ply=ply,
                     quiet=bool(tag.get("quiet_preparation")),deficit=bool(tag.get("deficit")))
            r["old_v7_z"]=pairs(dict(r,z=raw))
            r=coach.add(board,legal,r,detail=True)
            obs=r["cf_observations"]
            # In audit only, also examine held-out baseline choices absent from
            # the deployed candidate shortlist. Never feed these to the model.
            audit=dict(obs)
            if obs:
                possible=set(torch.where(z>=z.max()-.400001)[0].tolist())
                for i in sorted((possible | {int(raw.argmax()),int(r["old_v7_z"].argmax())}) - set(obs)):
                    x=coach.examine(board,chess.Move.from_uci(legal[i]))
                    x.update(uci=legal[i],risk=bool(r["f"][i,4]) or x["risk_pv"],
                             initiative=x["immediate"]>=.1 or x["delay"]>=.1)
                    audit[i]=x
            r["cf_audit"]=audit
            # Retrospective response validation only; not consumed by fit/score.
            r["actual_reply"]=moves[ply+1].uci() if ply+1<len(moves) else None
            seen.append(r)
        board.push(m)
    if len(seen)!=len(by_ply):
        raise ValueError("unmatched historical position")
    return seen

def collect(args):
    groups=verified_split(args.data)[args.partition]
    rr=records(args.data/(args.partition+".jsonl"))
    if not set(rr)<=set(groups) or not rr:
        raise ValueError("position file has unexpected game IDs")
    if args.partition=="screen" and set(rr)!=set(groups):
        raise ValueError("screen must contain all 48 games")
    args.cache.mkdir(parents=True,exist_ok=True)
    index=sorted(rr)[args.index::args.shards]
    pairs=Candidate.load(args.pairs)
    with CounterfactualEngine(args.stockfish,tuple(args.nodes)) as coach:
        for i in index:
            dest=args.cache/f"{args.partition}-{i:03d}.pt"
            if dest.exists():continue
            g=groups[i]
            rows=matched_rows(g,i,rr[i],coach,pairs)
            if args.partition=="screen" and len(rows)!=sum(1 for _ in chess_turns(g)):
                raise ValueError("incomplete full screen")
            tmp=dest.with_suffix(".tmp")
            torch.save({"game":fingerprint([key(g)]),"rows":rows,
                        "nodes":list(args.nodes),"schema":1},tmp)
            tmp.replace(dest)
            print(args.partition,i,len(rows),sum(len(r["cf_observations"]) for r in rows),flush=True)

def chess_turns(g):
    side=side_for(g,"Tal"); b=g.board()
    for i,m in enumerate(g.mainline_moves()):
        if b.turn==side: yield i
        b.push(m)

def load_groups(args,part, games):
    result=[]
    rr=records(args.data/(part+".jsonl"))
    for i in sorted(rr):
        x=torch.load(args.cache/f"{part}-{i:03d}.pt",weights_only=True)
        if x["game"]!=fingerprint([key(games[i])]) or x["schema"]!=1 or x["nodes"]!=list(args.nodes):
            raise ValueError("counterfactual cache mismatch")
        if sorted(r["ply"] for r in x["rows"])!=sorted(rr[i]):
            raise ValueError("cache position mismatch")
        result.append(x["rows"])
    return result

def audit(groups, policies):
    arrays={name:[] for name in policies}
    names=("examined","risk","regretful_risk","compensated_risk","initiative",
           "quiet","delayed_quiet","hard_defense")
    context=defaultdict(int)
    for rows in groups:
        res={name:[0]*len(names) for name in policies}
        for r in rows:
            obs=r["cf_audit"]
            if not obs: continue
            context["eligible_positions"]+=1
            q=[v for v in obs.values() if v["quiet"]]
            a=[v for v in obs.values() if v["initiative"]]
            context["paired_quiet_initiative_positions"]+=int(any(x is not y for x in q for y in a))
            context["near_equal_quiet_initiative_positions"]+=int(any(x is not y and
                all(abs(i-j)<=35 for i,j in zip(x["quality"],y["quality"])) for x in q for y in a))
            context["multi_line_4ply_candidates"]+=sum(x["near"]>=2 and x["full"]==x["near"] for x in obs.values())
            context["searched_candidates"]+=len(obs)
            actual=obs.get(r["y"])
            if actual and r["actual_reply"] and actual["worst_agree"] and min(actual["gap"])>=50:
                context["stable_hard_actual_moves"]+=1
                context["historical_reply_matched_top_defense"]+=int(r["actual_reply"]==actual["worst_uci"])
            best=[max(o["quality"][k] for o in obs.values()) for k in range(2)]
            for name,p in policies.items():
                selected=int(p(r).argmax())
                if selected not in obs: raise ValueError("comparison selection lacks equal-budget audit")
                v=obs[selected]
                delta=[b-i for b,i in zip(best,v["quality"])]
                c=[1,v["risk"],v["risk"] and min(delta)>=100,v["risk"] and max(delta)<=35,
                   v["initiative"],v["quiet"],v["quiet"] and v["delay"]>=.10,
                   v["worst_agree"] and min(v["gap"])>=50]
                res[name]=[a+b for a,b in zip(res[name],c)]
        for n in res: arrays[n].append(res[n])
    ids=np.random.default_rng(83).integers(len(groups),size=(3000,len(groups)))
    arr={n:np.asarray(x) for n,x in arrays.items()}
    joined={}
    for n,x in arr.items():
        total=x.sum(0)
        joined[n]={k:{"count":int(total[i]),"n":int(total[0]),
                 "vs_v6_rate_ci95":paired(x[:,[i,0]],arr["v6_internal"][:,[i,0]],ids)}
                   for i,k in enumerate(names) if i}
    return {"support":dict(context),"policies":joined}

def matched_report(groups,policies,seen):
    ids=np.random.default_rng(83).integers(len(groups),size=(3000,len(groups)))
    stats={n:rows_metrics(groups,p,seen) for n,p in policies.items()}
    out={}
    for n,(buckets,motifs,dist) in stats.items():
        out[n]={}
        for bucket,x in buckets.items():
            hits,loss,N=x.sum(0)
            s=bucket.startswith(("three","five"))
            d={"hits":int(hits),"n":int(N),"accuracy":float(hits/N) if N else None,
               "nll":float(loss/N) if N and not s else None}
            for ref in ("foundation","v6_internal","v7_prior"):
                if ref==n:continue
                base=stats[ref][0][bucket]
                d["vs_"+ref]={"accuracy_ci95":paired(x[:,[0,2]],base[:,[0,2]],ids),
                    "nll_ci95":None if s else paired(x[:,[1,2]],base[:,[1,2]],ids)}
            out[n][bucket]=d
        for k,m in motifs.items():
            opp,actual,chosen,expect,fp,tp=m.sum(0)
            out[n]["motif_"+k]={"opportunities":int(opp),"actual":int(actual),
                "false_positives":int(fp),"true_positives":int(tp),"selected":int(chosen)}
        n0,top3,changed,gained,lost,tv=dist.sum(0)
        out[n]["distribution"]={"top3":float(top3/n0),"changed_top1_vs_v6":int(changed),
            "corrected_picks_vs_v6":int(gained),"lost_correct_picks_vs_v6":int(lost),
            "tv_vs_v6":float(tv/n0)}
    return out

def policies():
    return {"foundation":lambda r:r["foundation_z"],"v6_internal":lambda r:r["z"],
            "v7_prior":lambda r:r["old_v7_z"]}

def fit(args):
    from research.v7_counterfactual_fit import fit_model
    games=verified_split(args.data)
    tr=load_groups(args,"fit",games["fit"]);dv=load_groups(args,"dev",games["dev"])
    out=args.output;out.mkdir(parents=True,exist_ok=False)
    pp=policies()
    for mode in ("likelihood","targeted"):
        model=fit_model(tr,mode=mode)
        model.save(out/(mode+".json"))
        pp[mode]=model
    seen={r["fen_key"] for g in tr for r in g}
    with torch.no_grad(): write(out/"development.json",matched_report(dv,pp,seen))
    write(out/"freeze.json",{"games":{p:len(x) for p,x in (("fit",tr),("dev",dv))},
        "decisions":{p:sum(map(len,x)) for p,x in (("fit",tr),("dev",dv))},
        "nodes":args.nodes,"settings":{"likelihood":"fit module defaults","targeted":"fit module defaults"},
        "candidates":{mode:hashlib.sha256((out/(mode+".json")).read_bytes()).hexdigest()
                       for mode in ("likelihood","targeted")},
        "input_sha256":{p:hashlib.sha256((args.data/(p+".jsonl")).read_bytes()).hexdigest()
                       for p in ("fit","dev")},
        "v7_prior_sha256":hashlib.sha256(args.pairs.read_bytes()).hexdigest()})

def score(args):
    from research.v7_counterfactual_fit import CounterfactualFit
    games=verified_split(args.data)
    tr=load_groups(args,"fit",games["fit"])
    frozen=json.loads((args.output/"freeze.json").read_text())
    pp=policies()
    for mode,h in frozen["candidates"].items():
        fname=args.output/(mode+".json")
        if hashlib.sha256(fname.read_bytes()).hexdigest()!=h:raise ValueError("frozen model mismatch")
        pp[mode]=CounterfactualFit.load(fname)
    for p,h in frozen["input_sha256"].items():
        if hashlib.sha256((args.data/(p+".jsonl")).read_bytes()).hexdigest()!=h:
            raise ValueError("fit or dev provenance changed after freeze")
    screen=load_groups(args,"screen",games["screen"])
    seen={r["fen_key"] for g in tr for r in g}
    with torch.no_grad():
        write(args.output/"screen.json",dict(
            games=len(screen),positions=sum(map(len,screen)),hash=fingerprint([key(g) for g in games["screen"].values()]),
            screen_logits_sha256=hashlib.sha256((args.data/"screen.jsonl").read_bytes()).hexdigest(),
            matched=matched_report(screen,pp,seen),counterfactual=audit(screen,pp)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("collect","fit","score"))
    for n in ("data","cache","output","pairs"):
        p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--stockfish",type=Path)
    p.add_argument("--nodes",type=int,nargs=2,default=[250,1000])
    p.add_argument("--partition",choices=PARTS)
    p.add_argument("--shards",type=int,default=1)
    p.add_argument("--index",type=int,default=0)
    args=p.parse_args()
    torch.set_num_threads(1)
    if args.action=="collect":
        if not (args.partition and args.stockfish and 0<=args.index<args.shards):p.error("missing collect arguments")
        collect(args)
    elif args.action=="fit": fit(args)
    else: score(args)

if __name__=="__main__":
    main()
