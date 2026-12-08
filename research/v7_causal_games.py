"""Small closed-loop style audit from fixed openings, entirely offline."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import chess
import chess.engine
import chess.pgn
import numpy as np
import torch

from research.unseen_benchmark import ranked, read_games
from research.v6_historical_calibration import Calibration, NAMES
from research.v7_causal_benchmark import load_v6_adapter
from research.v7_causal_candidate import Candidate
from research.v7_causal_history import causal_row, snapshot
from research.v7_completed_style_audit import counts, combine

OPENINGS={"sicilian":("e2e4","c7c5","g1f3","d7d6","d2d4","c5d4","f3d4","g8f6"),
          "queens_gambit":("d2d4","d7d5","c2c4","e7e6","b1c3","g8f6","c1g5","f8e7")}

def play(ref, policy, line, side, engine, nodes, cap, opening):
    b=chess.Board()
    stats=defaultdict(lambda:np.zeros((len(NAMES),2),dtype=np.int64))
    name="Tal-candidate";states=[snapshot(b,side)];engine_game=object()
    for u in line:
        b.push_uci(u);states.append(snapshot(b,side))
    while not b.outcome(claim_draw=True) and b.ply()<cap:
        if b.turn==side:
            legal,r=causal_row(b,side,states)
            _,p=ranked(ref,b)
            r["z"]=torch.tensor([max(p[u],1e-12) for u in legal]).log()
            with torch.no_grad(): idx=int((r["z"] if policy is None else policy(r)).argmax())
            move=chess.Move.from_uci(legal[idx])
            phase,check,material=r["phase"],r["forced"],r["material"]
            if phase!="opening":
                material="behind" if material<=-2 else "ahead" if material>=2 else "balanced"
                stats[phase,check,material][:,0]+=r["mask"].numpy()
                stats[phase,check,material][:,1]+=(r["f"][idx]*r["mask"]).numpy().astype(np.int64)
        else:
            move=engine.play(b,chess.engine.Limit(nodes=nodes),game=engine_game).move
        if move not in b.legal_moves: raise ValueError("illegal game move")
        b.push(move);states.append(snapshot(b,side))
    game=chess.pgn.Game.from_board(b)
    result=b.outcome(claim_draw=True)
    game.headers["Result"]=result.result() if result else "*"
    game.headers["Event"]="Offline Tal style audit: "+opening
    game.headers["White"]=name if side else "Stockfish"
    game.headers["Black"]="Stockfish" if side else name
    return game,dict(opening=opening,color="white" if side else "black",
                     result=game.headers["Result"],plies=b.ply(),
                     reason=result.termination.name if result else "cap_unfinished"),dict(stats)

def matched(historical, simulations, min_opportunities=5):
    """Compare only fixed supported strata common to every policy."""
    sim={name:combine(games) for name,games in simulations.items()}
    supports=set(historical)
    for x in sim.values(): supports&=set(x)
    out={}
    for i,motif in enumerate(NAMES):
        eligible=[k for k in sorted(supports) if historical[k][i,0]>=min_opportunities
                  and min(x[k][i,0] for x in sim.values())>=min_opportunities]
        # All policies share the fixed historical mixture as weights.
        nh=sum(historical[k][i,0] for k in eligible)
        out[motif]={"strata":len(eligible),"historical_support":int(nh),
            "historical_rate":float(sum(historical[k][i,1] for k in eligible)/nh) if nh else None,
            "policies":{
                n:{"matched_opportunities":int(sum(x[k][i,0] for k in eligible)),
                   "all_opportunities":int(sum(v[i,0] for v in x.values())),
                   "standardized_rate":float(sum(historical[k][i,0]*x[k][i,1]/x[k][i,0] for k in eligible)/nh) if nh else None}
                for n,x in sim.items()}}
    return out

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","history-model","historical-pgn","stockfish","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--history-only",action="store_true",help="run just the supplied residual against the fixed opponents")
    a.add_argument("--v6-calibration",type=Path)
    a.add_argument("--v6-internal",type=Path)
    a.add_argument("--nodes",type=int,default=600)
    a.add_argument("--cap",type=int,default=200)
    args=a.parse_args()
    from server import FrozenPolicy
    ref=FrozenPolicy(args.assets,2)
    models={"foundation_and_v6_serving":None,"v7_history":Candidate.load(args.history_model)}
    if args.v6_calibration:
        c=Calibration()
        c.load_state_dict(torch.load(args.v6_calibration,weights_only=True,map_location="cpu")["state"],strict=True)
        models["v6_calibration"]=c.eval()
    if args.v6_internal: models["v6_internal"]=None
    if args.history_only: models={"v7_history":models["v7_history"]}
    args.output.mkdir(parents=True,exist_ok=False)
    gmetrics={}
    gamesets={}
    with chess.engine.SimpleEngine.popen_uci(str(args.stockfish)) as engine:
        engine.configure({"Threads":1,"Hash":32})
        engine_name=engine.id["name"]
        for name,policy in models.items():
            # Only replace the reference in memory after all other arms finish.
            if name=="v6_internal": load_v6_adapter(ref,args.v6_internal)
            gamesets[name]=[];gmetrics[name]=[]
            with (args.output/(name+".pgn")).open("w") as f:
                for opening,line in OPENINGS.items():
                    for side in (chess.WHITE,chess.BLACK):
                        g,r,s=play(ref,policy,line,side,engine,args.nodes,args.cap,opening)
                        print(g,file=f,end="\n\n",flush=True)
                        print(name,r,flush=True)
                        gmetrics[name].append(r)
                        if r["result"]!="*": gamesets[name].append(s)
    hg=combine([counts(g,"Tal") for g in read_games(args.historical_pgn)])
    hg={k:v for k,v in hg.items() if k[0]!="opening"}
    report={"games":gmetrics,"rates":matched(hg,gamesets),"engine":engine_name,"nodes":args.nodes,
            "engine_sha256":hashlib.sha256(args.stockfish.read_bytes()).hexdigest(),
            "cap":args.cap,"notes":["Only legally completed rollouts are included in motif rates.",
                "Four games per policy are descriptive; no reliable closed-loop uncertainty interval.",
                "Identical fixed opening prefixes; claimable draws permitted; forced prefix excluded."]}
    (args.output/"games.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")

if __name__=="__main__":
    main()
