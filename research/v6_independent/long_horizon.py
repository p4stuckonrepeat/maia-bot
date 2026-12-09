"""Bounded native-neural continuation experiment for isolated arenas.

No outside engine in this module, no FEN/online game input, no deployment.
A narrow policy rollout is a hypothesis about likely continuations, not
an exhaustive tactical proof or calibrated human opponent model.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import chess
import torch
from research.v6_independent import foundation_loader as foundation

ROOT_K=3
REPLY_K=2
CAP=.5
HORIZONS=(2,6)

def legal_distribution(board,pred):
    p={u:float(v) for u,v in pred.moves.items()}
    if set(p)!={m.uci() for m in board.legal_moves} or any(not math.isfinite(v) or v<0 for v in p.values()) or abs(sum(p.values())-1)>2e-6:
        raise ValueError("invalid native legal distribution")
    return p

def ranked(p,k):
    return sorted(p,key=lambda u:(-p[u],u))[:k]

def value(board,root_side,pred):
    end=board.outcome(claim_draw=True)
    if end is not None:
        return .5 if end.winner is None else float(end.winner==root_side)
    if pred is None:raise ValueError("missing nonterminal prediction")
    w=pred.wdl
    xs=[float(w.win),float(w.draw),float(w.loss)]
    if not all(math.isfinite(x) and 0<=x<=1 for x in xs) or abs(sum(xs)-1)>2e-6:
        raise ValueError("invalid WDL")
    return unit_interval((xs[0] if board.turn==root_side else xs[2])+.5*xs[1],"native WDL value")

def push(board,u):
    b=board.copy(stack=True)
    m=chess.Move.from_uci(u)
    if m not in b.legal_moves:raise ValueError("illegal native continuation")
    b.push(m)
    return b

def unit_interval(x,context):
    # Float32 softmax and sums can exceed 1 by a few ULPs. Reject
    # materially invalid values; clamp only documented numerical tolerance.
    if not math.isfinite(x) or not -2e-6<=x<=1+2e-6:
        raise ValueError(f"{context}: out-of-range value {x!r}")
    return min(1.,max(0.,x))

def corrected(p,scores):
    """Preserve native probability mass outside the fixed candidate pool."""
    top=ranked(p,ROOT_K)
    if set(scores)!=set(top):
        raise ValueError("continuation candidate support mismatch")
    scores={u:unit_interval(v,"continuation score") for u,v in scores.items()}
    mass=sum(p[u] for u in top)
    # A range of at most one nat between any two adjustments.
    q={u:p[u]*math.exp(CAP*(2*scores[u]-1)) for u in top}
    total=sum(q.values())
    if mass<=0 or total<=0:raise ValueError("invalid candidate mass")
    return {u:(q[u]*mass/total if u in q else v) for u,v in p.items()}

@dataclass
class Line:
    root:str
    weight:float
    board:chess.Board
    covered_mass:float

class ContinuationPolicy:
    def __init__(self,ref,horizon):
        if horizon not in HORIZONS:raise ValueError("unregistered horizon")
        self.ref,self.horizon=ref,horizon
        self.decisions=0
        self.reply_mass_sum=0.
        self.reply_cases=0

    @torch.inference_mode()
    def predict(self,boards):
        from chessds_dsc.predictor import PositionInput
        active=[(i,b) for i,b in enumerate(boards) if not b.is_game_over(claim_draw=True)]
        out=[None]*len(boards)
        if active:
            predictions=self.ref.net.predict_batch([PositionInput(b) for _,b in active])
            for (i,b),pred in zip(active,predictions,strict=True):
                legal_distribution(b,pred)
                out[i]=pred
        return out

    def evidence(self,b):
        if b.is_game_over(claim_draw=True):raise ValueError("terminal standalone position")
        side=b.turn
        p=legal_distribution(b,self.predict([b])[0])
        top=ranked(p,ROOT_K)
        children=[push(b,u) for u in top]
        first=self.predict(children)
        lines=[]
        for u,child,pred in zip(top,children,first,strict=True):
            if pred is None:
                lines.append(Line(u,1.,child,1.));continue
            replies=legal_distribution(child,pred)
            subset=ranked(replies,REPLY_K)
            mass=sum(replies[r] for r in subset)
            coverage=unit_interval(mass,"defender reply coverage")
            if mass<=0:raise ValueError("zero reply coverage")
            self.reply_mass_sum+=coverage
            self.reply_cases+=1
            for r in subset:
                lines.append(Line(u,replies[r]/mass,push(child,r),coverage))
        # Horizon 2: candidate plus defender reply. Horizon 6: four
        # more alternating native decisions. Full causal board stacks
        # are retained, and terminal states are carried forward.
        for _ in range(self.horizon-2):
            predictions=self.predict([x.board for x in lines])
            for line,pred in zip(lines,predictions,strict=True):
                if pred is not None:
                    line.board=push(line.board,ranked(legal_distribution(line.board,pred),1)[0])
        predictions=self.predict([x.board for x in lines])
        grouped={u:[] for u in top}
        for line,pred in zip(lines,predictions,strict=True):
            grouped[line.root].append((line.weight,value(line.board,side,pred),line.covered_mass))
        scores={}
        for u,parts in grouped.items():
            w=sum(a for a,_,_ in parts)
            if abs(w-1)>2e-6:raise ValueError("reply weights do not normalize")
            avg=sum(a*v for a,v,_ in parts)
            worst=min(v for _,v,_ in parts)
            # Shrink evidence toward neutral when sampled replies omit
            # substantial policy mass. No bonus for checks or sacrifices.
            coverage=parts[0][2]
            scores[u]=unit_interval(.5+coverage*(.5*avg+.5*worst-.5),"aggregate continuation")
        self.decisions+=1
        return p,scores

    def weights(self,b):
        p,scores=self.evidence(b)
        return corrected(p,scores)

    def __call__(self,b,rng=None):
        p=self.weights(b)
        return ranked(p,1)[0]

def load(checkpoint_path,horizon=6,threads=2,mode="practice",style=False,book=False):
    if mode!="practice" or style or book:raise ValueError("isolated arena only")
    ref=foundation.load(checkpoint_path,"dsc-150m",threads=threads)
    return ContinuationPolicy(ref,horizon)
