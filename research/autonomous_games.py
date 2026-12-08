"""Standalone simulation only; generate complete games for research, not live advice."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random

import chess
import chess.engine
import chess.pgn
import torch

from research.strategic_pilot import Residual, history, move_features, material, king_pressure, mobility
from research.unseen_benchmark import ranked, phase

def terminal(b):
    return b.outcome(claim_draw=True)

def choose(scores, rng, temperature):
    keys=sorted(scores)
    if not keys:
        raise ValueError("empty scores")
    if temperature==0:
        return min(keys,key=lambda u:(-scores[u],u))
    peak=max(scores.values())
    weights=[math.exp(max(-80,(scores[u]-peak)/temperature)) for u in keys]
    return rng.choices(keys,weights=weights,k=1)[0]

class Reference:
    def __init__(self, policy, checkpoint=None):
        self.policy=policy
        self.adapter=None
        if checkpoint:
            ck=torch.load(checkpoint,map_location="cpu",weights_only=True)
            self.window=int(ck["window"])
            if self.window not in (8,16,32,64):
                raise ValueError("invalid window")
            width=ck["state"]["net.0.weight"].shape[1]
            self.adapter=Residual(width)
            self.adapter.load_state_dict(ck["state"],strict=True)
            self.adapter.eval()

    @torch.no_grad()
    def scores(self,b):
        order,probs=ranked(self.policy,b)
        if self.adapter is None:
            return {u:math.log(max(probs[u],1e-12)) for u in order}
        legal=sorted(m.uci() for m in b.legal_moves)
        context=history(b,b.turn,self.window)
        x=torch.tensor([move_features(b,u,context) for u in legal],dtype=torch.float32)
        z=torch.tensor([max(probs.get(u,0.),1e-12) for u in legal]).log()
        return dict(zip(legal,self.adapter(x,z).tolist()))

def describe_move(b,m):
    side=b.turn
    before=material(b,side)-material(b,not side)
    p0=king_pressure(b,side)
    opponent_pressure=king_pressure(b,not side)
    mob0=mobility(b,side)
    piece=b.piece_type_at(m.from_square)
    capture=b.is_capture(m)
    check=b.gives_check(m)
    b.push(m)
    try:
        return {"capture":int(capture),"check":int(check),
                "quiet":int(not capture and not check),
                "pawn_move":int(piece==chess.PAWN),
                "material_delta":material(b,side)-material(b,not side)-before,
                "pressure_delta":king_pressure(b,side)-p0,
                "defensive_pressure_reduction":opponent_pressure-king_pressure(b,not side),
                "mobility_delta":mobility(b,side)-mob0}
    finally:
        b.pop()

def opponent_profile(b,side,window=32):
    """Causal observed tendencies, no opponent identity or future game information."""
    replay=b.copy(stack=True)
    records=[]
    for _ in range(window):
        if not replay.move_stack:
            break
        m=replay.pop()
        if replay.turn!=side:
            records.append(describe_move(replay,m))
    n=len(records)
    return {k:sum(r[k] for r in records)/n if n else 0. for k in
            ("capture","check","quiet","pawn_move","pressure_delta","defensive_pressure_reduction")}|{"observations":n}

def style_scores(ref,b,style):
    base=ref.scores(b)
    if style=="reference":
        return base
    out={}
    for u,s in base.items():
        f=describe_move(b,chess.Move.from_uci(u))
        # Deliberately simple controlled opponent policies, not grandmaster identities.
        shift={"aggressive":1.5*f["check"]+2*f["pressure_delta"],
               "positional":1.5*f["mobility_delta"]+.5*f["quiet"],
               "defensive":3*f["defensive_pressure_reduction"]-.6*f["check"],
               "exchange":.8*f["capture"]}[style]
        out[u]=s+shift
    return out

def play(ref,opponent,style,tal_side,seed,limit,temperature,engine=None,nodes=2000):
    b=chess.Board()
    rng=random.Random(seed)
    records=[]
    while not terminal(b) and len(b.move_stack)<limit:
        side=b.turn
        if side==tal_side:
            u=choose(ref.scores(b),rng,temperature)
        elif style=="engine":
            u=engine.play(b,chess.engine.Limit(nodes=nodes)).move.uci()
        else:
            u=choose(style_scores(opponent,b,style),rng,temperature)
        m=chess.Move.from_uci(u)
        if m not in b.legal_moves:
            raise RuntimeError("illegal policy move")
        f=describe_move(b,m)
        records.append(f|{"ply":len(b.move_stack),"tal":side==tal_side,"phase":phase(b),
                          "profile":opponent_profile(b,side) if side==tal_side else None,
                          "material_before":material(b,tal_side)-material(b,not tal_side)})
        b.push(m)
    result=terminal(b)
    g=chess.pgn.Game.from_board(b)
    g.headers["White"]="Tal-candidate" if tal_side else style
    g.headers["Black"]=style if tal_side else "Tal-candidate"
    g.headers["Result"]=result.result() if result else "*"
    g.headers["Event"]="Offline standalone simulation"
    # A cap is unfinished, never silently counted as a draw or training label.
    tal_records=[r for r in records if r["tal"]]
    deficits=[]
    for i,r in enumerate(records):
        if not r["tal"] or i+2>=len(records):
            continue
        # Observational material-drop proxy after an opponent response.
        # Not a verified sacrifice: can include an opponent tactic.
        if records[i+2]["material_before"]<=r["material_before"]-2:
            future=records[i+2:min(i+12,len(records))]
            deficits.append({"ply":i,"recovered_within_10_plies":any(x["material_before"]>=r["material_before"] for x in future),
                             "full_followup":len(future)==10})
    return g,{"seed":seed,"tal_color":"white" if tal_side else "black","opponent":style,
              "result":g.headers["Result"],"termination":result.termination.name if result else "ply_cap_unfinished",
              "plies":len(b.move_stack),"tal_moves":len(tal_records),
              "motifs":{k:sum(r[k] for r in tal_records) for k in ("check","capture","quiet","pawn_move","pressure_delta","defensive_pressure_reduction")},
              "material_drop_proxies":deficits,"trajectory":records}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--assets",type=Path,required=True)
    p.add_argument("--checkpoint",type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--games-per-color",type=int,default=2)
    p.add_argument("--max-plies",type=int,default=300)
    p.add_argument("--seed",type=int,default=83)
    p.add_argument("--temperature",type=float,default=.7)
    p.add_argument("--stockfish")
    p.add_argument("--nodes",type=int,default=2000)
    a=p.parse_args()
    if not (1<=a.games_per_color<=100 and 4<=a.max_plies<=512 and a.temperature>=0 and a.nodes>0):
        p.error("invalid simulation budget")
    from server import FrozenPolicy
    policy=FrozenPolicy(a.assets,2)
    base=Reference(policy)
    candidate=Reference(policy,a.checkpoint)
    a.output.mkdir(parents=True,exist_ok=False)
    engine=chess.engine.SimpleEngine.popen_uci(a.stockfish) if a.stockfish else None
    styles=["reference","aggressive","positional","defensive","exchange"]+(["engine"] if engine else [])
    results=[]
    try:
        if engine:
            engine.configure({"Threads":1,"Hash":64})
        for label,ref in [("baseline",base),("candidate",candidate)]:
            if label=="candidate" and not a.checkpoint:
                continue
            with (a.output/(label+".pgn")).open("w") as f:
                for style in styles:
                    for side in chess.COLORS:
                        for i in range(a.games_per_color):
                            g,r=play(ref,base,style,side,a.seed+i,a.max_plies,a.temperature,engine,a.nodes)
                            print(g,file=f,end="\n\n")
                            f.flush()
                            results.append(r|{"model":label})
                            (a.output/"games.json").write_text(json.dumps(results,indent=2,allow_nan=False))
    finally:
        if engine:
            engine.quit()
    print(json.dumps({"games":len(results),"terminations":dict(Counter(r["termination"] for r in results)),"note":"Exploratory autonomous games; style opponents and motif counts are proxies. Unfinished games are not draws."},indent=2))

if __name__=="__main__":
    main()
