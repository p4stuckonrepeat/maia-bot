"""Historical-only audit of sustained compensation and quiet attack preparation.

Analyze realized continuations, not private player intent. No live input or
move-recommendation output. Engine scores at two budgets are proxies.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import statistics
import chess
import chess.engine
from research.unseen_benchmark import read_games, distinct, key, fingerprint, overlap, side_for, phase
from research.strategic_pilot import material, king_pressure, mobility

def state(board,side):
    return {"material":material(board,side)-material(board,not side),
            "pressure":king_pressure(board,side),"counterpressure":king_pressure(board,not side),
            "mobility":mobility(board,side)-mobility(board,not side)}

def evaluate(engine,board,side,nodes):
    if board.is_game_over():
        outcome=board.outcome()
        return 0 if outcome.winner is None else 10000 if outcome.winner==side else -10000
    return engine.analyse(board,chess.engine.Limit(nodes=nodes))["score"].pov(side).score(mate_score=10000)

def candidates(g):
    side=side_for(g,"Tal");b=g.board();moves=list(g.mainline_moves())
    outcome="draw" if g.headers["Result"]=="1/2-1/2" else "win" if (g.headers["Result"]=="1-0")==bool(side) else "loss"
    for i,m in enumerate(moves):
        if b.turn==side and b.fullmove_number>15 and len(moves)-i>=10:
            pre=state(b,side);quiet=not b.is_capture(m) and not b.gives_check(m)
            q=b.copy(stack=True);trajectory=[]
            for j,u in enumerate(moves[i:i+20],1):
                q.push(u)
                if j in (2,4,6,10,20):
                    trajectory.append((j,state(q,side)))
            vals=dict(trajectory)
            # Sustained deficits differ from temporary recaptures.
            deficit=all(vals[h]["material"]<=pre["material"]-2 for h in (2,4,6))
            quiet_preparation=quiet and vals[10]["pressure"]>=pre["pressure"]+.15 and vals[4]["material"]>=pre["material"]-1
            if deficit or quiet_preparation:
                yield b.copy(stack=True),m,{"ply":i,"phase":phase(b),"result":outcome,"deficit":deficit,
                    "quiet_preparation":quiet_preparation,"trajectory":trajectory,"before":pre}
        b.push(m)

def audit(games,engine,nodes,max_per_game):
    rows=[]
    for gi,g in enumerate(games):
        for b,m,r in list(candidates(g))[:max_per_game]:
            scores=[]
            for budget in (nodes,4*nodes):
                before=evaluate(engine,b,b.turn,budget)
                side=b.turn;b.push(m)
                try:
                    after=evaluate(engine,b,side,budget)
                finally:
                    b.pop()
                scores.append(max(0,before-after))
            r.update(game=gi,loss_low=scores[0],loss_high=scores[1],
                     both_low_loss=max(scores)<=75,both_high_loss=min(scores)>=150,
                     budget_disagreement=abs(scores[0]-scores[1]))
            rows.append(r)
    return rows

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        for label,yes in (("sustained_deficit",r["deficit"]),("quiet_preparation",r["quiet_preparation"])):
            if yes:
                groups[label].append(r);groups[label+"_"+r["result"]].append(r)
    return {k:{"positions":len(v),"games":len({r["game"] for r in v}),
               "both_low_loss":sum(r["both_low_loss"] for r in v),
               "both_high_loss":sum(r["both_high_loss"] for r in v),
               "median_budget_disagreement":statistics.median(r["budget_disagreement"] for r in v)}
            for k,v in groups.items()}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--pgn",type=Path,required=True)
    a.add_argument("--stockfish",required=True)
    a.add_argument("--nodes",type=int,default=3000)
    a.add_argument("--max-per-game",type=int,default=4)
    a.add_argument("--output",type=Path,required=True)
    args=a.parse_args()
    if args.nodes<1 or args.max_per_game<1:
        a.error("positive budgets required")
    games=list(distinct(read_games(args.pgn)))
    with chess.engine.SimpleEngine.popen_uci(args.stockfish) as e:
        e.configure({"Threads":1,"Hash":64})
        rows=audit(games,e,args.nodes,args.max_per_game)
    report={"games":len(games),"fingerprint":fingerprint([key(g) for g in games]),
            "nodes":[args.nodes,4*args.nodes],"metrics":summarize(rows),"rows":rows,
            "limitations":["Realized trajectories are retrospective labels, not causal intent.",
            "Selection caps favor earlier qualifying positions within games.",
            "Sustained deficits are not verified voluntary sacrifices; pressure increase is not proof of a plan.",
            "Finite engine budgets cannot prove soundness. No deployment or live inference."]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2),flush=True)
if __name__=="__main__":
    main()
