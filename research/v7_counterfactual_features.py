"""Offline-only Tal v7 counterfactual features; no historical future input."""
from __future__ import annotations

import chess
import chess.engine
import torch

from research.strategic_pilot import king_pressure, material
from research.unseen_benchmark import phase

NAMES=("risk","regret_low","regret_high","defense_gap_low","defense_gap_high",
       "delayed_pressure","quiet","initiative")
DEFAULT_NODES=(250,1000)

def shortlist(board,legal,row):
    if phase(board)!="middlegame" or board.is_check() or len(legal)<4:
        return []
    order=torch.argsort(row["z"],descending=True,stable=True).tolist()
    take=list(order[:3])
    quiet=[i for i in order if not row["f"][i,0] and not row["f"][i,1]]
    press=[i for i in order if row["f"][i,2] or row["f"][i,5]]
    for options in (quiet,press):
        if options and options[0] not in take: take.append(options[0])
    return take

def net(board, side):
    return material(board,side)-material(board,not side)

class CounterfactualEngine:
    def __init__(self,path, nodes=DEFAULT_NODES, replies=3):
        if len(nodes)!=2 or not (0<nodes[0]<nodes[1]) or not 2<=replies<=4:
            raise ValueError("invalid bounded coach settings")
        self.engine=chess.engine.SimpleEngine.popen_uci(str(path))
        self.engine.configure({"Threads":1,"Hash":8})
        self.nodes=tuple(nodes); self.replies=replies
    def __enter__(self): return self
    def __exit__(self,*args): self.engine.quit()

    def examine(self,board,move):
        side=board.turn
        start=net(board,side)
        before=king_pressure(board,side)
        quiet=not board.gives_check(move) and not board.is_capture(move)
        board.push(move)
        try:
            immediate=king_pressure(board,side)-before
            end=board.outcome(claim_draw=False)
            if end:
                score=0 if end.winner is None else 1500 if end.winner==side else -1500
                return dict(quality=(score,score),gap=(0,0),coverage=(0,0),
                            delay=0.,full=0,near=0,risk_pv=False,quiet=quiet,immediate=immediate,
                            worst_uci=None,worst_agree=False)
            results=[]
            for budget in self.nodes:
                self.engine.configure({"Clear Hash":None})
                ar=self.engine.analyse(board,chess.engine.Limit(nodes=budget),
                                       multipv=min(self.replies,board.legal_moves.count()))
                vals=[(x["score"].pov(side).score(mate_score=1500),x["pv"]) for x in ar if x.get("pv")]
                if not vals: raise RuntimeError("no opponent reply from offline coach")
                results.append(sorted(vals,key=lambda x:(x[0],x[1][0].uci())))
            near=full=0
            supported=[]
            risk=False
            for score,pv in results[-1]:
                if score-results[-1][0][0]>40:continue
                near+=1
                q=board.copy(stack=False)
                last=[]
                for u in pv[:4]:
                    if u not in q.legal_moves: raise ValueError("illegal coach PV")
                    q.push(u)
                    last.append((net(q,side),king_pressure(q,side)-before))
                if len(last)==4:
                    full+=1
                    supported.append(min(last[2][1],last[3][1])-max(0.,immediate))
                if len(last)>=3:
                    risk |= max(last[0][0],last[2][0])<=start-2
            # A single shallow PV must not imply a plan survived a second defense.
            delay=min(supported) if full>=2 and full==near else 0.
            return dict(quality=tuple(x[0][0] for x in results),
                        gap=tuple(x[1][0]-x[0][0] if len(x)>1 else 0 for x in results),
                        coverage=tuple(len(x) for x in results),delay=max(0.,delay),
                        full=full, near=near,risk_pv=bool(risk),quiet=quiet,immediate=immediate,
                        worst_uci=results[-1][0][1][0].uci(),
                        worst_agree=results[0][0][1][0]==results[-1][0][1][0])
        finally: board.pop()

    def add(self,board,legal,row,foundation_z=None,detail=False):
        selected=shortlist(board,legal,row)
        out=dict(row,cf=torch.zeros((len(legal),len(NAMES))),
                 cf_mask=torch.zeros(len(legal),dtype=torch.bool))
        obs={i:self.examine(board,chess.Move.from_uci(legal[i])) for i in selected}
        best=tuple(max(x["quality"][k] for x in obs.values()) for k in range(2)) if obs else (0,0)
        for i,x in obs.items():
            regret=tuple(best[k]-x["quality"][k] for k in range(2))
            risk=bool(row["f"][i,4]) or x["risk_pv"]
            initiative=x["immediate"]>=.10 or x["delay"]>=.10
            out["cf"][i]=torch.tensor([float(risk),*(min(4.,v/100.) for v in regret),
                         *(min(4.,v/100.) for v in x["gap"]),min(2.,x["delay"]),
                         float(x["quiet"]),float(initiative)])
            out["cf_mask"][i]=True
            if detail:x.update(uci=legal[i],regret=regret,risk=risk,initiative=initiative)
        if detail:out["cf_observations"]=obs
        return out
