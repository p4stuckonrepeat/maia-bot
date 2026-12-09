"""Experimental offline Tal continuation policy; no engine or network access."""
from collections import Counter
import atexit
import hashlib
import json
import math
import random

import chess
from research.v6_independent.adaptive_horizon import TalBook
from research.v6_independent.long_horizon import (
    ContinuationPolicy, legal_distribution, ranked, value, push,
)
from research.v6_independent import foundation_loader as foundation

PIECE = {1:1, 2:3, 3:3, 4:5, 5:9, 6:0}
MAX_BOARDS = 93

def material(b, side):
    return sum(v*(len(b.pieces(t,side))-len(b.pieces(t,not side)))
               for t,v in PIECE.items())

def pressure(b, side):
    king=b.king(not side)
    if king is None:return 0
    ring=chess.SquareSet(chess.BB_KING_ATTACKS[king]) | chess.SquareSet([king])
    return sum(len(b.attackers(side,sq)) for sq in ring)

def tactical_priority(b,u):
    m=chess.Move.from_uci(u)
    victim=chess.PAWN if b.is_en_passant(m) else b.piece_type_at(m.to_square)
    child=push(b,u)
    if child.is_checkmate():return 100
    # Counterattack on an opposing queen/rook, not just captures/checks.
    attacks=child.attacks(m.to_square)
    major=sum(PIECE[t] for t in (chess.ROOK,chess.QUEEN)
              for sq in child.pieces(t,child.turn) if sq in attacks)
    return 8*int(b.gives_check(m))+2*PIECE.get(victim,0)+major+8*int(bool(m.promotion))

def quiet_gain(b,u):
    m=chess.Move.from_uci(u)
    if b.is_capture(m) or b.gives_check(m) or m.promotion:return 0
    return pressure(push(b,u),b.turn)-pressure(b,b.turn)

def reply_pool(b,p,k=3):
    top=ranked(p,min(k-1,len(p)))
    remainder=[u for u in p if u not in top]
    if remainder:
        top.append(max(remainder,key=lambda u:(tactical_priority(b,u),p[u],u)))
    return top

def triggers(b,p,top,coverage,spread):
    out=[]
    if len(top)>1 and p[top[0]]<=1.8*p[top[1]]:out.append("close")
    if min(coverage,default=1)<.55:out.append("wide_replies")
    if b.is_check() or any(tactical_priority(b,u)>=7 for u in top):out.append("forcing")
    if any(quiet_gain(b,u)>=2 for u in top):out.append("quiet_pressure")
    if abs(material(b,b.turn))>=2:out.append("imbalance")
    if spread>=.18:out.append("volatile")
    return out

def correction(p,scores):
    # Stronger but bounded native-WDL correction; no sacrifice/check bonuses.
    mass=sum(p[u] for u in scores)
    z={u:p[u]*math.exp(2.5*(s-.5)) for u,s in scores.items()}
    norm=sum(z.values())
    return {u:(mass*z[u]/norm if u in z else v) for u,v in p.items()}

class ResearchPolicy(ContinuationPolicy):
    def __init__(self,ref):
        super().__init__(ref,2)
        self.counts=Counter()
        self.last_depth=2
        self.last_boards=0
    def batch(self,boards):
        self.last_boards+=len(boards)
        if self.last_boards>MAX_BOARDS:raise RuntimeError("evaluation budget exceeded")
        return self.predict(boards)
    def advance(self,lines,preds,side):
        # Native best continuation for our side, then compare the opponent's
        # most likely response and a tactical alternative by native WDL.
        own=[]
        for (root,w,b),pred in zip(lines,preds,strict=True):
            c=b if pred is None else push(b,ranked(legal_distribution(b,pred),1)[0])
            own.append((root,w,c))
        op=self.batch([b for _,_,b in own])
        choices=[]; owners=[]
        for i,((root,w,b),pred) in enumerate(zip(own,op,strict=True)):
            if pred is None:
                choices.append(b);owners.append(i);continue
            for u in reply_pool(b,legal_distribution(b,pred),2):
                choices.append(push(b,u));owners.append(i)
        predictions=self.batch(choices)
        selected={}
        for i,b,pred in zip(owners,choices,predictions,strict=True):
            v=value(b,side,pred)
            if i not in selected or v<selected[i][0]:selected[i]=(v,b,pred)
        return [(r,w,selected[i][1]) for i,(r,w,_) in enumerate(own)], [selected[i][2] for i in range(len(own))]
    def scores(self,lines,preds,side):
        groups={}
        for (u,w,b),pred in zip(lines,preds,strict=True):
            groups.setdefault(u,[]).append((w,value(b,side,pred)))
        return {u:.4*sum(w*v for w,v in g)+.6*min(v for _,v in g) for u,g in groups.items()}
    def weights(self,b):
        if b.is_game_over(claim_draw=True):raise ValueError("terminal position")
        self.last_boards=0
        self.decisions+=1
        side=b.turn
        p=legal_distribution(b,self.batch([b])[0])
        top=ranked(p,3)
        mates=[u for u in p if push(b,u).is_checkmate()]
        if mates:
            self.last_depth=1;self.counts["depth_1"]+=1
            return {u:float(u==ranked({u:p[u] for u in mates},1)[0]) for u in p}
        quiet=[u for u in p if u not in top and p[u]>=.025 and quiet_gain(b,u)>=2]
        if quiet:
            top.append(max(quiet,key=lambda u:(quiet_gain(b,u),p[u],u)))
            self.counts["quiet_candidate"]+=1
        children=[push(b,u) for u in top]
        first=self.batch(children)
        lines=[];coverage=[]
        for u,c,pred in zip(top,children,first,strict=True):
            if pred is None:
                lines.append((u,1.,c));coverage.append(1.);continue
            replies=legal_distribution(c,pred)
            pool=reply_pool(c,replies)
            mass=sum(replies[r] for r in pool)
            coverage.append(mass)
            self.counts["defensive_alternative"]+=int(len(pool)>2 and pool[-1] not in ranked(replies,3))
            lines.extend((u,replies[r]/mass,push(c,r)) for r in pool)
        preds=self.batch([c for _,_,c in lines])
        s2=self.scores(lines,preds,side)
        q2=correction(p,s2)
        reasons=triggers(b,p,top,coverage,max(s2.values())-min(s2.values()))
        self.counts.update("trigger_"+r for r in reasons)
        depth=2;final=s2
        if reasons:
            lines,preds=self.advance(lines,preds,side)
            s4=self.scores(lines,preds,side)
            depth=4
            final={u:.3*s2[u]+.7*s4[u] for u in s2}
            drift=max(abs(s4[u]-s2[u]) for u in s2)
            if (set(reasons)&{"forcing","quiet_pressure","imbalance","volatile"} or
                drift>=.10 or ranked(correction(p,s4),1)!=ranked(q2,1)):
                lines,preds=self.advance(lines,preds,side)
                s6=self.scores(lines,preds,side)
                depth=6
                final={u:.15*s2[u]+.30*s4[u]+.55*s6[u] for u in s2}
        q=correction(p,final)
        self.last_depth=depth
        self.counts["depth_"+str(depth)]+=1
        self.counts["overrides"]+=int(ranked(q,1)!=ranked(q2,1))
        self.counts["boards"]+=self.last_boards
        return q

class DiverseBook(TalBook):
    def pick(self,b,rng=None):
        if b.fullmove_number>12:return None
        from bot.book import key
        entries=self.data["white" if b.turn else "black"].get(key(b),{})
        legal={m.uci() for m in b.legal_moves}
        usable={u:n for u,n in entries.items() if u in legal and isinstance(n,(int,float)) and n>0}
        if not usable:return None
        # Keep historically established alternatives, avoid one-off entries
        # unless no supported alternative exists. Reproducible per seed.
        threshold=max(2,.12*max(usable.values()))
        options=sorted(u for u,n in usable.items() if n>=threshold) or sorted(usable)
        if rng is None:
            seed=int.from_bytes(hashlib.sha256(b.fen().encode()).digest()[:8],"big")
            rng=random.Random(seed)
        return rng.choices(options,weights=[usable[u]**.75 for u in options],k=1)[0]

def load(checkpoint_path,threads=2,mode="practice",style=False,book=False):
    if mode!="practice" or style or book:raise ValueError("offline no-book control only")
    policy=ResearchPolicy(foundation.load(checkpoint_path,"dsc-150m",threads=threads))
    atexit.register(lambda:print("TAL72_TELEMETRY "+json.dumps(dict(policy.counts),sort_keys=True),flush=True))
    return policy
