"""Offline-only, shared-variates chess temperature and pressure-persistence audit."""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import numpy as np
import torch

from research import v7_counterfactual_rollouts as base
from research.v7_preference_rollouts import OPENINGS, fixtures, verified_scores
from research.unseen_benchmark import phase, ranked, read_games, side_for
from research.strategic_pilot import king_pressure
from research.v6_historical_calibration import coordinated

TEMPERATURES = (0.45, 0.70)

def common_uniform(seed, opening, color, index):
    # 53 bits of exact binary precision, midpoint in each bin.
    packet=json.dumps([seed,opening,color,index],separators=(",",":")).encode()
    return ((int.from_bytes(hashlib.sha256(packet).digest()[:8],"big")>>12)+0.5)/2**52

def choose(legal, probability, temperature, u):
    if set(legal)!=set(probability) or len(legal)!=len(probability) or not 0<u<1:
        raise ValueError("invalid aligned policy or draw")
    order=sorted(legal,key=lambda k:(-probability[k],k))
    logits=np.log(np.asarray([max(probability[u],1e-300) for u in order],dtype=np.float64))
    weights=np.exp((logits-logits[0])/temperature)
    dist=weights/weights.sum()
    i=int(np.searchsorted(dist.cumsum(),u,side="right"))
    i=min(i,len(order)-1)
    return order[i],i+1,float(dist[i]),order[0]

def run(a):
    from chessds_dsc.predictor import PositionInput
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,a.threads)
    name=f"temp_{int(round(a.temperature*100)):02d}"
    items=fixtures(a.opening or OPENINGS)
    results=[]
    a.output.mkdir(parents=True,exist_ok=True)
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as engine, (a.output/(name+".pgn")).open("x") as f:
        engine.configure({"Threads":1,"Hash":32})
        engine_name=engine.id["name"]
        while items:
            pending=[]
            for g in items:
                outcome=g.board.outcome(claim_draw=True)
                if not outcome and g.board.ply()<a.cap and g.board.turn!=g.side:
                    g.push(engine.play(g.board,chess.engine.Limit(nodes=a.nodes),game=object()).move)
                    outcome=g.board.outcome(claim_draw=True)
                if outcome or g.board.ply()>=a.cap:
                    r=g.finish(name,outcome,f)
                    r["sampler"]=getattr(g,"sampler",[])
                    results.append(r)
                    print(name,r["opening"],r["color"],r["result"],r["reason"],r["plies"],flush=True)
                else:
                    pending.append(g)
            for i in range(0,len(pending),a.batch):
                batch=pending[i:i+a.batch]
                predictions=ref.model.predict_batch([PositionInput(g.board) for g in batch])
                for g,pred in zip(batch,predictions,strict=True):
                    legal,row=base.causal_row(g.board,g.side,g.states)
                    _,p=ranked(ref,g.board,pred)
                    u=common_uniform(a.seed,g.opening,"white" if g.side else "black",g.decisions)
                    move,rank,prob,top=choose(legal,p,a.temperature,u)
                    if not hasattr(g,"sampler"):
                        g.sampler=[]
                    g.sampler.append(dict(ply=g.board.ply(),u=u,uci=move,rank=rank,p_native=p[move],
                                          p_tempered=prob,native_first=top))
                    g.observe(row,legal.index(move))
                    g.push(chess.Move.from_uci(move))
            items=pending
    base.dump(a.output/(name+".json"),dict(arm=name,games=results,engine=engine_name,
        engine_sha256=base.digest(a.stockfish),nodes=a.nodes,cap=a.cap,batch=a.batch,threads=a.threads,
        config_sha256=base.digest(a.assets/"dsc-150m-v1.json"),
        weights_sha256=base.digest(a.assets/"dsc-150m-v1.safetensors"),
        model_sha256=None,adapter_sha256=None,temperature=a.temperature,seed=a.seed))

MOTIFS=("launch","launch_survives_reply","launch_survives_two_replies",
        "coordinated_sustained_launch","quiet_preparation_then_sustained",
        "own_king_pressure_rises_on_launch")

def persistence(g, side, prefix=0):
    """Descriptive actual-branch metrics; not labels used at inference."""
    b=g.board()
    states=[]
    for move in g.mainline_moves():
        states.append((b.turn,phase(b),king_pressure(b,side),king_pressure(b,not side),
                       coordinated(b,side),bool(b.is_capture(move) or b.gives_check(move))))
        b.push(move)
    states.append((b.turn,phase(b),king_pressure(b,side),king_pressure(b,not side),coordinated(b,side),False))
    record=defaultdict(lambda:{k:[0,0] for k in MOTIFS})
    for i,now in enumerate(states[:-1]):
        if i<prefix or now[0]!=side or now[1]=="opening":
            continue
        r=record[now[1]]
        after=states[i+1]
        launch=after[2]-now[2]>=0.10-1e-9
        r["launch"][0]+=int(launch); r["launch"][1]+=1
        if launch:
            r["own_king_pressure_rises_on_launch"][0]+=int(after[3]-now[3]>=0.10-1e-9)
            r["own_king_pressure_rises_on_launch"][1]+=1
        if i+2<len(states):
            survived=states[i+2][2]-now[2]>=0.10-1e-9
            r["launch_survives_reply"][0]+=int(launch and survived)
            r["launch_survives_reply"][1]+=int(launch)
            if i+4<len(states):
                later=states[i+4]
                survived_two=survived and later[2]-now[2]>=0.10-1e-9
                r["launch_survives_two_replies"][0]+=int(launch and survived_two)
                r["launch_survives_two_replies"][1]+=int(launch)
                r["coordinated_sustained_launch"][0]+=int(launch and survived_two and later[4]>now[4])
                r["coordinated_sustained_launch"][1]+=1
                quiet=not now[5] and not launch
                r["quiet_preparation_then_sustained"][0]+=int(quiet and
                    states[i+3][2]-now[2]>=0.10-1e-9 and later[2]-now[2]>=0.10-1e-9)
                r["quiet_preparation_then_sustained"][1]+=int(quiet)
    return dict(record)

def pgndata(jsonpath):
    report=json.loads(jsonpath.read_text())
    verified_scores(jsonpath,jsonpath.with_suffix(".pgn"))
    results={}
    with jsonpath.with_suffix(".pgn").open() as f:
        while g:=chess.pgn.read_game(f):
            side=side_for(g,"Tal research")
            opening=g.headers["Event"].split(": ",1)[1]
            color="white" if side else "black"
            r=next(r for r in report["games"] if (r["opening"],r["color"])==(opening,color))
            sample=r.get("sampler",[])
            if "sampler" in r:
                moves=list(g.mainline_moves())
                after_prefix=[(i,m.uci()) for i,m in enumerate(moves)
                    if i>=len(r["prefix"]) and (i%2==0)==side]
                if [(x["ply"],x["uci"]) for x in sample]!=after_prefix:
                    raise ValueError("sample moves do not match PGN")
            results[opening,color]={"stats":persistence(g,side,len(r["prefix"])),
                                    "score":r["result"],"turns":r["policy_turns"],
                                    "sample":sample}
    return report,results

def ratio(records, motif, ph="middlegame"):
    nums=[x.get(ph,{}).get(motif,[0,0]) for x in records]
    return (sum(i for i,_ in nums),sum(j for _,j in nums))

def measure(a):
    historical=[persistence(g,side_for(g,"Tal")) for g in read_games(a.historical_pgn)]
    supplied=[*a.greedy,*a.runs]
    arms=defaultdict(dict)
    pins=set()
    meta={}
    for path in supplied:
        r,gs=pgndata(path)
        key=(r["arm"])
        if arms[key].keys() & gs.keys():
            raise ValueError("duplicate fixture")
        arms[key].update(gs)
        pins.add(tuple(r[k] for k in ("engine_sha256","nodes","cap","batch","threads","config_sha256","weights_sha256")))
        if key!="foundation":
            meta[key]=(r["temperature"],r["seed"])
            for (op,color),g in gs.items():
                sample=g["sample"]
                if len(sample)!=g["turns"]:
                    raise ValueError("missing samples")
                for i,row in enumerate(sample):
                    if row["u"]!=common_uniform(r["seed"],op,color,i):
                        raise ValueError("inconsistent keyed variate")
    if len(pins)!=1 or set(arms)!={"foundation","temp_45","temp_70"} or len({v[1] for v in meta.values()})!=1:
        raise ValueError("match settings, three arms and shared seed required")
    expected={(o,c) for o in OPENINGS for c in ("white","black")}
    if any(v.keys()!=expected for v in arms.values()):
        raise ValueError("all twelve paired openings required")
    rng=random.Random(a.bootstrap_seed)
    oo=list(OPENINGS)
    draws=[rng.choices(oo,k=len(oo)) for _ in range(a.reps)]
    by_opening={k:{o:[v[o,c]["stats"] for c in ("white","black")] for o in oo} for k,v in arms.items()}
    report={}
    for phase_ in ("middlegame","endgame"):
        report[phase_]={}
        for motif in MOTIFS:
            h,k=ratio(historical,motif,phase_); hist=float(h/k) if k else None
            rows={}
            op={n:{o:ratio(gs,motif,phase_) for o,gs in v.items()} for n,v in by_opening.items()}
            for name,v in op.items():
                n,k=map(sum,zip(*v.values()))
                rows[name]={"hits":n,"opportunities":k,"rate":n/k if k else None}
                if name=="foundation":
                    continue
                def rate(which,s):
                    hits,n=map(sum,zip(*(op[which][o] for o in s)))
                    return hits/n if n else None
                est=rate(name,oo); orig=rate("foundation",oo)
                vals=[]
                for sample in draws:
                    x,b=rate(name,sample),rate("foundation",sample)
                    if x is not None and b is not None:
                        vals.append((x-b,abs(x-hist)-abs(b-hist) if hist is not None else 0))
                rows[name].update(rate_delta_vs_greedy=est-orig if est is not None and orig is not None else None,
                    rate_delta_95ci=list(np.quantile([v[0] for v in vals],[.025,.975])) if len(vals)>=max(100,.8*a.reps) else None,
                    style_gap_delta_95ci=list(np.quantile([v[1] for v in vals],[.025,.975]))
                        if hist is not None and len(vals)>=max(100,.8*a.reps) else None,
                    valid_bootstrap_replicates=len(vals))
            contrasts=[]
            for sample in draws:
                lo,hi=rate("temp_45",sample),rate("temp_70",sample)
                if lo is not None and hi is not None:
                    contrasts.append(hi-lo)
            lo,hi=rate("temp_45",oo),rate("temp_70",oo)
            report[phase_][motif]={"historical_rate":hist,"historical_hits":h,
                "historical_opportunities":ratio(historical,motif,phase_)[1],"arms":rows,
                "temp70_minus_temp45": hi-lo if lo is not None and hi is not None else None,
                "temp70_minus_temp45_95ci":list(np.quantile(contrasts,[.025,.975]))
                    if len(contrasts)>=max(100,.8*a.reps) else None,
                "direct_valid_bootstrap_replicates":len(contrasts)}
    outcomes={}
    for n,gs in arms.items():
        w=sum(r["score"]==("1-0" if c=="white" else "0-1") for (_,c),r in gs.items())
        d=sum(r["score"]=="1/2-1/2" for r in gs.values())
        c=sum(r["score"]=="*" for r in gs.values())
        turns=sum(r["turns"] for r in gs.values())
        sampled=[x for r in gs.values() for x in r["sample"]]
        outcomes[n]={"wins":w,"draws":d,"losses":len(gs)-w-d-c,"capped":c,"policy_turns":turns,
            "non_top1":sum(x["rank"]>1 for x in sampled),"outside_native_top3":sum(x["rank"]>3 for x in sampled)}
    base.dump(a.output,dict(pins=list(pins)[0],historical_games=len(historical),historical_sha256=base.digest(a.historical_pgn),
        sample=meta,outcomes=outcomes,pressure_persistence=report,verified_games=sum(map(len,arms.values())),
        notes=["Only greedy decoding validates core historical behavior; this is a sampling diagnostic.",
        "Pressure persistence is causal game rollout after a move, measured retrospectively; it is not tactical soundness or private intent.",
        "Common random numbers are keyed to turn, not board; temperature changes divergent positions.",
        "Rates are phase-stratified with historical reference fixed; opponent, opening distribution and tactical opportunity still confound imitation.",
        "Both colors stay paired in a 12-opening bootstrap. One fixed seed per opening/color and intervals conditional on that design.",
        "Caps are not drawn games; descriptive rates use actually observed windows only, independently of terminal/cap state."]))

def main():
    q=argparse.ArgumentParser(description=__doc__)
    modes=q.add_subparsers(dest="command",required=True)
    r=modes.add_parser("run")
    for x in ("assets","stockfish","output"):
        r.add_argument("--"+x,type=Path,required=True)
    r.add_argument("--temperature",type=float,choices=TEMPERATURES,required=True)
    r.add_argument("--seed",type=int,default=50803)
    r.add_argument("--nodes",type=int,default=600)
    r.add_argument("--cap",type=int,default=240)
    r.add_argument("--batch",type=int,default=8)
    r.add_argument("--threads",type=int,default=2)
    r.add_argument("--opening",choices=OPENINGS,action="append")
    s=modes.add_parser("measure")
    s.add_argument("--greedy",nargs="+",type=Path,required=True)
    s.add_argument("--runs",nargs="+",type=Path,required=True)
    s.add_argument("--historical-pgn",type=Path,required=True)
    s.add_argument("--output",type=Path,required=True)
    s.add_argument("--bootstrap-seed",type=int,default=65083)
    s.add_argument("--reps",type=int,default=1500)
    a=q.parse_args()
    if a.command=="run":
        if min(a.nodes,a.batch,a.threads)<1 or a.cap<=10:
            q.error("positive nodes/batch/threads and cap>10 required")
        run(a)
    else:
        measure(a)

if __name__=="__main__":
    main()
