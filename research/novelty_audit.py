"""Offline audit of completed autonomous games against historical reference games."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics

import chess
import chess.engine
from research.unseen_benchmark import read_games, distinct, key, fingerprint
from research.strategic_pilot import material, king_pressure
from research.autonomous_games import describe_move

def position_key(b):
    # Transposition-aware: legal en passant, castling rights and side to move.
    return " ".join(b.fen(en_passant="legal").split()[:4])

def archive(games):
    seen=set()
    for g in games:
        b=g.board()
        for m in g.mainline_moves():
            seen.add((position_key(b),m.uci()))
            b.push(m)
    return seen

def fixed_score(engine,b,nodes,side):
    return engine.analyse(b,chess.engine.Limit(nodes=nodes))["score"].pov(side).score(mate_score=10000)

def audit(games,known,engine,nodes,player):
    output=[]
    for gi,g in enumerate(games):
        b=g.board()
        moves=list(g.mainline_moves())
        for i,m in enumerate(moves):
            side=b.turn
            name=g.headers.get("White" if side else "Black","")
            if player.casefold() not in name.casefold():
                b.push(m);continue
            move=describe_move(b,m)
            novel=(position_key(b),m.uci()) not in known
            before=material(b,side)-material(b,not side)
            pressure=king_pressure(b,side)
            follow=b.copy(stack=True)
            samples=[]
            for j,u in enumerate(moves[i:i+30],1):
                follow.push(u)
                if j in (2,10,20,30):
                    samples.append({"plies":j,"material":material(follow,side)-material(follow,not side),
                                    "pressure":king_pressure(follow,side)})
            deficit=bool(samples and samples[0]["material"]<=before-2)
            recovery=bool(deficit and any(x["material"]>=before for x in samples[1:]))
            if novel or deficit:
                score0=fixed_score(engine,b,nodes,side)
                score1=fixed_score(engine,b,4*nodes,side)
                b.push(m)
                try:
                    after0=fixed_score(engine,b,nodes,side) if not b.is_game_over() else None
                    after1=fixed_score(engine,b,4*nodes,side) if not b.is_game_over() else None
                finally:
                    b.pop()
                loss0=max(0,score0-after0) if after0 is not None else None
                loss1=max(0,score1-after1) if after1 is not None else None
                output.append({"game":gi,"ply":i,"archive_novel":novel,"material_deficit_proxy":deficit,
                               "material_recovered":recovery,"followup":samples,"initial_pressure":pressure,
                               "quiet":bool(move["quiet"]),"cp_loss_low":loss0,"cp_loss_high":loss1,
                               "low_loss_at_both_budgets":loss0 is not None and loss1 is not None and max(loss0,loss1)<=50})
            b.push(m)
    return output

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--completed-pgn",type=Path,required=True)
    p.add_argument("--archive-pgn",type=Path,action="append",required=True)
    p.add_argument("--stockfish",required=True)
    p.add_argument("--nodes",type=int,default=2000)
    p.add_argument("--player",default="Tal-candidate")
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.nodes<=0:
        p.error("nodes must be positive")
    games=list(distinct(read_games(a.completed_pgn)))
    refs=list(distinct(g for path in a.archive_pgn for g in read_games(path)))
    if not games or not refs:
        raise ValueError("nonempty corpora required")
    with chess.engine.SimpleEngine.popen_uci(a.stockfish) as e:
        e.configure({"Threads":1,"Hash":64})
        rows=audit(games,archive(refs),e,a.nodes,a.player)
    report={"games":len(games),"archive_games":len(refs),"archive_fingerprint":fingerprint([key(g) for g in refs]),
            "nodes":[a.nodes,4*a.nodes],"counts":dict(Counter(k for r in rows for k in ("archive_novel","material_deficit_proxy","material_recovered","low_loss_at_both_budgets") if r[k])),
            "rows":rows,"limitations":["Novelty is relative to the supplied archive, not all chess history or pretraining.","Material deficits include blunders and forced exchanges; not verified sacrifices.","Finite engine budgets and pressure proxies do not establish creative intent, soundness or human defensive difficulty."]}
    with a.output.open("x") as f:
        json.dump(report,f,indent=2,allow_nan=False)

if __name__=="__main__":
    main()
