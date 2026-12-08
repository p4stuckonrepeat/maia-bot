"""Offline-only, predeclared sixteen-opening matched Tal standalone stress audit."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

import chess
import chess.pgn
import numpy as np

from research import v7_attack_decoding as decode
from research import v7_counterfactual_rollouts as base
from research import v7_preference_rollouts as pref
from research.unseen_benchmark import read_games, phase, side_for, key
from research.v7_attack_motifs import game_rows, carry_ids, zone_units

OLD = dict(pref.OPENINGS)
NEW = {
 "alekhine_modern":"e4 Nf6 e5 Nd5 d4 d6 Nf3 Bg4 Be2 e6",
 "benoni_modern":"d4 Nf6 c4 c5 d5 e6 Nc3 exd5 cxd5 d6",
 "gruenfeld_exchange":"d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3",
 "trompowsky_ne4":"d4 Nf6 Bg5 Ne4 Bf4 c5 f3 Qa5+ c3 Nf6",
}
ALL={**OLD,**NEW}
ARMS=("foundation","v6_internal","v7_pairs","temp_45")
PINS=("engine_sha256","nodes","cap","batch","threads","config_sha256","weights_sha256")
METRICS=("launch","launch_before_move_26","persistent_given_launch","coherent_given_launch",
 "quiet_coherent_given_launch","counterpressure_given_launch","coherent_material_drop_given_launch",
 "played_no_launch_with_choice","defensive_decline_with_choice","endgame_decline_with_choice")

def run(a):
    base.OPENINGS=pref.OPENINGS=decode.OPENINGS=NEW
    cfg={**vars(a),"opening":list(NEW),"suffix":"","color":None}
    if a.arm=="temp_45":
        decode.run(SimpleNamespace(**{**cfg,"temperature":.45,"seed":50803}))
    else:
        base.run(SimpleNamespace(**cfg))

def opening_moves(opening):
    b=chess.Board()
    return tuple(b.push_san(s).uci() for s in ALL[opening].split())

def load_pgn(path, selected, expected_openings, cap):
    result={n:{} for n in selected}
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.errors: raise ValueError(f"PGN parse failure: {path.name}")
            side=side_for(g,"Tal research")
            label=g.headers["White" if side else "Black"].removeprefix("Tal research ")
            if label not in result:continue
            opening=g.headers["Event"].split(": ",1)[1]
            color="white" if side else "black"
            fixture=opening,color
            if fixture in result[label] or opening not in expected_openings:
                raise ValueError("fixture does not match fixed opening plan")
            if g.headers["Black" if side else "White"]!="Stockfish 17.1":
                raise ValueError("wrong opponent")
            board=g.board()
            moves=key(g)
            for u in moves:board.push_uci(u)
            prefix=opening_moves(opening)
            end=board.outcome(claim_draw=True)
            reason=end.termination.name if end else "cap_unfinished"
            if (moves[:len(prefix)]!=prefix or board.ply()>cap
                or (not end and board.ply()!=cap) or g.headers["Result"]!=(end.result() if end else "*")
                or g.headers.get("Termination")!=reason):
                raise ValueError(f"PGN opening, termination, legality, or cap mismatch: {fixture}")
            result[label][fixture]=g
    wants={(o,c) for o in expected_openings for c in ("white","black")}
    if any(v.keys()!=wants for v in result.values()):
        raise ValueError(f"incomplete expected fixtures in {path.name}")
    return result

def provenance(d):
    p4=json.loads((d/"reused/p4-measurements.json").read_text())
    p5=json.loads((d/"reused/p5-measurements.json").read_text())
    old4,old5=d/"reused/p4.pgn",d/"reused/p5.pgn"
    if base.digest(old4)!=p4["verification"]["pgn_sha256"] or base.digest(old5)!=p5["standalone_pgn_verification"]["sha256"]:
        raise ValueError("old PGN hash fails published provenance")
    pins=p4["fixed_rollout"]["pinned"]
    if tuple(pins[k] for k in PINS)!=tuple(p5["matched_decoding"]["pins"]):
        raise ValueError("old control/temperature runtime pins differ")
    games=load_pgn(old4,ARMS[:3],OLD,pins["cap"])
    t=load_pgn(old5,("foundation","temp_45"),OLD,pins["cap"])
    if any(key(g)!=key(t["foundation"][k]) for k,g in games["foundation"].items()):
        raise ValueError("reused foundation PGN sets disagree")
    games["temp_45"]=t["temp_45"]
    manifests={}
    for n in ARMS:
        p=d/"new"/(n+".json")
        r=json.loads(p.read_text())
        if r["arm"]!=n or any(r[k]!=pins[k] for k in PINS):
            raise ValueError(f"new {n} runtime differs")
        if n=="temp_45":
            if [r["temperature"],r["seed"]]!=p5["matched_decoding"]["sample"][n]:
                raise ValueError("temperature or shared random stream differs")
        elif [r["model_sha256"],r["adapter_sha256"]]!=p4["fixed_rollout"]["arm_model_hashes"][n]:
            raise ValueError("historical comparison policy checkpoint differs")
        pgn=p.with_suffix(".pgn")
        checked=pref.verified_scores(p,pgn)
        if len(checked)!=8:
            raise ValueError("new run count wrong")
        if n=="temp_45":
            # Module also verifies that stored samplers match played UCI and ply.
            parsed,_=decode.pgndata(p)
            for g in parsed["games"]:
                for i,row in enumerate(g["sampler"]):
                    if row["u"]!=decode.common_uniform(r["seed"],g["opening"],g["color"],i):
                        raise ValueError("new temperature draw did not use pinned stream")
        games[n].update(load_pgn(pgn,(n,),NEW,pins["cap"])[n])
        manifests[n]={"pgn_sha256":base.digest(pgn),"json_sha256":base.digest(p),
            "model_sha256":r["model_sha256"],"adapter_sha256":r["adapter_sha256"]}
    return games,dict(pins=pins,new=manifests,old_p4=base.digest(old4),old_p5=base.digest(old5),
                     prior_preferences_commit="24b154261d1997a546b08c862786eb9fb1776c75",
                     prior_sampling_seed=50803,prior_sampling_temperature=.45)

def measure_game(g,side):
    rr={r["ply"]:r for r in game_rows(g,side)}
    b=g.board();ids={s:s for s in b.piece_map()}
    s=np.zeros((len(METRICS),2),dtype=np.int32)
    launch_moves=[]
    for i,move in enumerate(g.mainline_moves()):
        if i in rr:
            r=rr[i]
            if r["eligible"]:
                launch=r["onset"]
                s[0]+=(launch,1)
                s[1]+=(launch and i//2+1<26,launch)
                s[2]+=(r["persistent"],launch)
                s[3]+=(r["coherent"],launch)
                s[4]+=(r["quiet_coherent"],launch)
                s[5]+=(r["counterpressure"],launch)
                s[6]+=(r["coherent"] and r["deficit"],launch)
                if launch:launch_moves.append(i//2+1)
            if r["phase"]!="opening" and r["legal_choices"]>1:
                own_phase=r["phase"]
                defensive=r["forced"] or r["own_pressure"]>=.25
                # One-ply, pin-aware geometric alternative availability; no evaluate/search.
                available=[bool(r["onset"])]
                before,old=zone_units(b,side,ids)
                for alt in b.legal_moves:
                    if alt==move:continue
                    nxt=dict(ids)
                    carry_ids(b,alt,nxt)
                    b.push(alt)
                    try:p,new=zone_units(b,side,nxt)
                    finally:b.pop()
                    available.append(p-before>=.10-1e-8 and len(new)>=2 and bool(new-old))
                    if any(available) and not all(available):break
                if any(available) and not all(available):
                    s[7]+=(not r["onset"],1)
                    if defensive:s[8]+=(not r["onset"],1)
                    if own_phase=="endgame":s[9]+=(not r["onset"],1)
        carry_ids(b,move,ids)
        b.push(move)
    return dict(counts=s,launch_fullmoves=launch_moves,result=g.headers["Result"],plies=len(b.move_stack))

def stats(rows,historical,families,reps,seed):
    hist=np.sum([g["counts"] for g in historical],axis=0)
    pairs={n:np.stack([sum(v[o,c]["counts"] for c in ("white","black")) for o in families]) for n,v in rows.items()}
    draw=np.random.default_rng(seed).integers(len(families),size=(reps,len(families)))
    resampled={n:x[draw].sum(1) for n,x in pairs.items()}
    totals={n:x.sum(0) for n,x in pairs.items()}
    def rate(a,b):
        return np.divide(a,b,out=np.full(np.broadcast(a,b).shape,np.nan),where=b>0)
    def clean(x):
        return float(x) if np.isfinite(x) else None
    def ci(a):
        use=np.isfinite(a)
        return np.quantile(a[use],[.025,.975]).tolist() if sum(use)>=max(100,.65*reps) else None
    output={}
    for i,m in enumerate(METRICS):
        hx,hn=hist[i]
        h=rate(hx,hn)
        br=rate(*totals["foundation"][i])
        bb=rate(*resampled["foundation"][:,i,:].T)
        arms={}
        for n in ARMS:
            x,y=totals[n][i]
            r=rate(x,y); brep=rate(*resampled[n][:,i,:].T)
            v=brep-bb
            arms[n]=dict(numerator=int(x),denominator=int(y),rate=clean(r),
                diff_from_greedy=clean(r-br),diff_95ci=ci(v),valid_bootstrap=int(np.isfinite(v).sum()),
                absolute_historical_gap_diff=clean(abs(r-h)-abs(br-h)),
                absolute_gap_diff_95ci=ci(np.abs(brep-h)-np.abs(bb-h)))
        output[m]=dict(historical_numerator=int(hx),historical_denominator=int(hn),historical_rate=clean(h),arms=arms)
    counts={}
    for arm,rs in rows.items():
        diag=Counter()
        lengths=[]
        for (opening,color),data in rs.items():
            if opening not in families:continue
            z=data["result"]
            diag["capped" if z=="*" else "draw" if z=="1/2-1/2" else "win" if (z=="1-0")== (color=="white") else "loss"]+=1
            lengths.extend(data["launch_fullmoves"])
        counts[arm]={**{k:diag[k] for k in ("win","draw","loss","capped")},
            "median_launch_fullmove":float(np.median(lengths)) if lengths else None}
    return dict(families=list(families),metrics=output,outcomes=counts,nominal_pairs=len(families))

def audit(a):
    games,meta=provenance(a.data)
    rows={n:{k:measure_game(g,k[1]=="white") for k,g in arms.items()} for n,arms in games.items()}
    hist=[measure_game(g,side_for(g,"Tal")) for g in read_games(a.historical_pgn)]
    final=dict(provenance=meta,verified_games=sum(map(len,games.values())),reference_games=len(hist),
        historical_sha256=base.digest(a.historical_pgn),reps=a.reps,seed=a.seed,
        full=stats(rows,hist,tuple(ALL),a.reps,a.seed),
        additional_only=stats(rows,hist,tuple(NEW),a.reps,a.seed+1))
    exact={}
    for n,gs in games.items():
        exact[n]={b:{tag:sum(key(g)==key(bs[k]) for k,g in gs.items() if k[0] in op)
                    for tag,op in (("full",ALL),("additional_only",NEW))}
            for b,bs in games.items() if b!=n}
    final["identical_full_move_sequences"]=exact
    final["notes"]=["All arms start at the same fixed position for each opening/color. The added subset has only four independent opening clusters.",
        "Pressure launch/persistence use phase5 pin-aware lineage, three opposing replies, fixed thresholds, and exclude censored windows.",
        "Compensation proxy is a coherent pressure sequence with a material drop sustained through its replies, not a proof of sacrifice, soundness, or intention.",
        "Decline is measured where at least one legal one-ply geometric launch and one nonlaunch exist. Defensive means in check or own ring pressure ≥.25.",
        "Historical reference faces other opposition. Capped games are not drawn games; descriptive outcome totals are not ratings.",
        ".45 is a preregistered exploratory sampling comparator only, chosen because one delayed-quiet proxy moved towards Tal with less likelihood distortion than .70.",
        "Intervals are exploratory opening-pair bootstraps, historical comparison conditioned on fixed reference. Separate added-only rates are not combined with any external cohort."]
    with (a.data/"standalone-games.pgn").open("x") as f:
        for n,gs in games.items():
            for fixture,g in sorted(gs.items()):print(g,file=f,end="\n\n")
    final["combined_pgn_sha256"]=base.digest(a.data/"standalone-games.pgn")
    base.dump(a.output,final)
    print(json.dumps({"games":final["verified_games"],"full":final["full"]["outcomes"],
        "new":final["additional_only"]["outcomes"]},indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_subparsers(dest="command",required=True)
    r=modes.add_parser("run")
    r.add_argument("--arm",choices=ARMS,required=True)
    for k in ("assets","stockfish","output"):r.add_argument("--"+k,type=Path,required=True)
    r.add_argument("--model",type=Path);r.add_argument("--v6-internal",type=Path)
    r.add_argument("--nodes",type=int,default=600);r.add_argument("--cap",type=int,default=240)
    r.add_argument("--threads",type=int,default=2);r.add_argument("--batch",type=int,default=8)
    q=modes.add_parser("audit")
    for k in ("data","historical-pgn","output"):q.add_argument("--"+k,type=Path,required=True)
    q.add_argument("--reps",type=int,default=2000);q.add_argument("--seed",type=int,default=8135)
    modes.add_parser("fixtures")
    a=p.parse_args()
    if a.command=="run":
        if a.arm=="v7_pairs" and not a.model:p.error("--model required")
        if a.arm=="v6_internal" and not a.v6_internal:p.error("--v6-internal required")
        run(a)
    elif a.command=="audit":audit(a)
    else:print(json.dumps({o:opening_moves(o) for o in ALL},indent=2))

if __name__=="__main__":
    main()
