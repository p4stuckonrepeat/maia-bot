"""Aggregate referee audit of completed standalone Tal games, after play.

Only replay-verified local arena trajectories. No candidate ranking or
recommendation output, no engine feedback into Tal, no model changes.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from statistics import mean

import chess
import chess.engine
import chess.pgn
from research.v6_independent import arena
from research.v6_independent.tactical import STOCKFISH_SHA

BUDGETS=(3000,15000)
DEPTHS=(10,14)
VALUES={1:1,2:3,3:3,4:5,5:9,6:0}

def material(b,side):
    return sum(VALUES[p.piece_type]*(1 if p.color==side else -1)
               for p in b.piece_map().values())

def phase(b):
    return "endgame" if sum(p.piece_type in (2,3,4,5) for p in b.piece_map().values())<=6 else "middlegame"

def anchors(path,meta,per_game):
    with path.open() as f:
        while g:=chess.pgn.read_game(f):
            if g.headers["Result"]=="*":
                continue
            o=g.headers["Event"].split(": ",1)[1]
            side=g.headers["White"]==meta["policy"]
            rec=dict(color="white" if side else "black",result=g.headers["Result"])
            lost=arena.point(rec)==0
            b=g.board();rows=[]
            for m in g.mainline_moves():
                if b.turn==side and b.ply()>=24 and b.legal_moves.count()>1:
                    ident=hashlib.sha256(f"{o}:{side}:{b.ply()}:audit-1".encode()).hexdigest()
                    rows.append((ident,b.copy(stack=True),m))
                b.push(m)
            # Fixed hash sampling independent of adjudicator and of move quality.
            for _,b,m in sorted(rows,key=lambda x:x[0])[:per_game]:
                yield o,side,lost,b,m

def score(info,side):
    if info.get("upperbound") or info.get("lowerbound"):
        return None
    s=info["score"].pov(side).score(mate_score=1500)
    return max(-1500,min(1500,s))

def inspect(e,b,m):
    losses=[]
    for nodes,depth in zip(BUDGETS,DEPTHS,strict=True):
        lim=chess.engine.Limit(nodes=nodes,depth=depth)
        best=score(e.analyse(b,lim,game=object()),b.turn)
        played=score(e.analyse(b,lim,root_moves=[m],game=object()),b.turn)
        losses.append(None if best is None or played is None else max(0,best-played))
    return losses

def summary(rows):
    known=[r for r in rows if None not in r["regret"]]
    return dict(positions=len(rows),games=len({r["game"] for r in rows}),
                unbounded_both=len(known),
                stable_150cp=sum(min(r["regret"])>=150 for r in known),
                stable_300cp=sum(min(r["regret"])>=300 for r in known),
                mean_high_budget_regret=mean(r["regret"][1] for r in known) if known else None)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("arena","stockfish","out"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--per-game",type=int,default=10)
    a=p.parse_args()
    if not 1<=a.per_game<=16:
        p.error("bounded sampling")
    meta,records=arena.verify(a.arena)
    if meta["checkpoint_sha256"]!="6981e5fee2be88e83cf161b1e5423c8ae1e21a0044d1c57a572add0546a3be62":
        raise ValueError("unexpected checkpoint")
    if arena.sha(a.stockfish)!=STOCKFISH_SHA:
        raise ValueError("unexpected independent referee")
    frozen=list(anchors(a.arena/"games.pgn",meta,a.per_game))
    groups=defaultdict(list)
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish)) as e:
        e.configure({"Threads":1,"Hash":32})
        for o,side,lost,b,m in frozen:
            row=dict(game=(o,side),regret=inspect(e,b,m))
            tags=["all","losses" if lost else "nonlosses",phase(b),
                  "check" if b.gives_check(m) else "capture" if b.is_capture(m) else "quiet_or_promotion",
                  "material_deficit" if material(b,side)<=-2 else "no_large_deficit",
                  "under_check" if b.is_check() else "not_under_check"]
            for tag in tags:groups[tag].append(row)
    report=dict(policy=meta["policy"],opponent_nodes=meta["nodes"],
                pgn_sha256=meta["pgn_sha256"],budgets=BUDGETS,depth_caps=DEPTHS,
                game_outcomes=arena.outcome(records),groups={k:summary(v) for k,v in sorted(groups.items())},
                limitations=["Fixed recorded moves, adjudicated only after completed games.",
                             "Bounded regret is not exact tactical truth; bound-marked results excluded.",
                             "Capped trajectories excluded from tactical audit; sampled positions are correlated.",
                             "Material deficit and quiet moves are descriptive, not proof of sacrifice or compensation.",
                             "No human Elo calibration or individual move predictions."])
    arena.write(a.out,report)
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    main()
