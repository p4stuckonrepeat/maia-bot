"""Small causal multi-ply check: explicit continuations rather than short engine PVs."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path
import random

import chess
import chess.engine
import torch

from research.strategic_pilot import king_pressure, material
from research.v7_counterfactual_benchmark import records, verified_split, write

def material_margin(b,side):
    return material(b,side)-material(b,not side)

def defense_paths(b,u,engine):
    side=b.turn
    pre=king_pressure(b,side)
    baseline_material=material_margin(b,side)
    board=b.copy(stack=True)
    board.push_uci(u)
    immediate=king_pressure(board,side)-pre
    if board.outcome(claim_draw=False):
        return {"paths":[],"immediate":immediate,"supported":False,"pressure_survives":False}
    selected=[]
    for budget in (1200,4800):
        engine.configure({"Clear Hash":None})
        values=engine.analyse(board,chess.engine.Limit(nodes=budget),multipv=min(4,board.legal_moves.count()))
        scores={x["pv"][0].uci():x["score"].pov(side).score(mate_score=1500) for x in values if x.get("pv")}
        if not scores:
            scores={}
        selected.append(scores)
    low,high=selected
    # A reply needs to be within 50 cp of the strongest examined reply at
    # *both* budgets. Missing or unstable replies are deliberately not used.
    common=sorted((u for u in high if u in low and
        high[u]-min(high.values())<=50 and low[u]-min(low.values())<=50),
        key=lambda u:(max(high[u]-min(high.values()),low[u]-min(low.values())),u))
    paths=[]
    for reply in common[:2]:
        clone=board.copy(stack=True); clone.push_uci(reply); sequence=[reply]
        values=[king_pressure(clone,side)-pre]
        mats=[material_margin(clone,side)-baseline_material]
        for _ in range(3):
            if clone.outcome(claim_draw=False): break
            engine.configure({"Clear Hash":None})
            move=engine.play(clone,chess.engine.Limit(nodes=1200)).move
            if move not in clone.legal_moves: raise ValueError("illegal coach continuation")
            clone.push(move); sequence.append(move.uci())
            values.append(king_pressure(clone,side)-pre)
            mats.append(material_margin(clone,side)-baseline_material)
        paths.append({"moves":sequence,"pressure_change":values,"material_change":mats})
    support=len(paths)==2 and all(len(x["moves"])==4 for x in paths)
    result=support and all(min(x["pressure_change"][2:])>=max(0.,immediate)+.10 for x in paths)
    return {"paths":paths,"immediate":immediate,"supported":support,"pressure_survives":result,
            "defenses_in_both_budgets":len(common),"examined_at_each_budget":[len(low),len(high)],
            "best_defense_cp":[min(low.values()) if low else None,min(high.values()) if high else None]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("data","cache","output","stockfish"):
        p.add_argument("--"+n,type=Path,required=True)
    p.add_argument("--count",type=int,default=16)
    a=p.parse_args()
    torch.set_num_threads(1)
    games=verified_split(a.data)["fit"]
    rr=records(a.data/"fit.jsonl")
    options=[]
    for path in sorted(a.cache.glob("fit-*.pt")):
        i=int(path.stem.split("-")[1])
        for r in torch.load(path,weights_only=True,map_location="cpu")["rows"]:
            obs=r["cf_observations"]
            q=[idx for idx,x in obs.items() if x["quiet"]]
            t=[idx for idx,x in obs.items() if x["initiative"] and not x["quiet"]]
            if q and t:
                z=r["z"]
                opts=min(((x,y) for x in q for y in t),
                    key=lambda xy:(max(abs(a-b) for a,b in zip(obs[xy[0]]["quality"],obs[xy[1]]["quality"])),
                                   -float(z[xy[0]]+z[xy[1]]),xy))
                if all(abs(x-y)<=75 for x,y in zip(obs[opts[0]]["quality"],obs[opts[1]]["quality"])):
                    options.append((i,r["ply"],obs[opts[0]]["uci"],obs[opts[1]]["uci"]))
    sample=random.Random(741).sample(options,min(a.count,len(options)))
    found=[]; totals=Counter()
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as e:
        e.configure({"Threads":1,"Hash":16})
        for i,ply,q,t in sample:
            b=games[i].board()
            for m in list(games[i].mainline_moves())[:ply]:b.push(m)
            assert b.fen()==rr[i][ply]["fen"]
            row={"game":i,"ply":ply,"quiet_move":q,"direct_attack":t}
            for kind,u in (("quiet",q),("direct",t)):
                v=defense_paths(b,u,e)
                row[kind]=v
                totals[kind+"_supported"]+=v["supported"]
                totals[kind+"_continued_pressure"]+=v["pressure_survives"]
            totals["both_supported"]+=row["quiet"]["supported"] and row["direct"]["supported"]
            found.append(row)
    result={"eligible_positions":len(options),"sample_positions":len(sample),
        "sample_games":len({i for i,*_ in sample}),"search_nodes":[1200,4800],
        "continuation_nodes":1200,"counts":dict(totals),"examples":found,
        "engine_sha256":hashlib.sha256(a.stockfish.read_bytes()).hexdigest(),
        "note":"Prespecified fit-pool diagnostic only; positions selected for comparable original shallow quality; no historical future used; neither intent nor a full reply search."}
    write(a.output,result);print(result["eligible_positions"],result["sample_positions"],dict(totals))
if __name__=="__main__": main()
