"""Bounded adaptive standalone reasoning. No external engine."""
from collections import Counter
import hashlib,json
from pathlib import Path
import chess
from bot.book import key
from research.v6_independent import foundation_loader as foundation
from research.v6_independent.long_horizon import (
    ContinuationPolicy,Line,ROOT_K,REPLY_K,legal_distribution,ranked,
    value,push,corrected,unit_interval,
)
BOOK_BLOB="604483f84d8244e722bd64892d40569771a9a8af"
REPLY_COVERAGE=.65
CLOSE_RATIO=1.4
DEEP_WEIGHT=.25

def forcing(b,u):
    m=chess.Move.from_uci(u)
    return b.is_check() or b.is_capture(m) or b.gives_check(m) or bool(m.promotion)

def extend_allowed(root,q,lines,preds):
    pair=ranked(q,2)
    if len(pair)<2 or q[pair[1]]<=0 or q[pair[0]]>CLOSE_RATIO*q[pair[1]]:
        return False
    relevant=[(x,pred) for x,pred in zip(lines,preds,strict=True) if x.root in pair]
    if {x.root for x,_ in relevant}!=set(pair) or any(x.covered_mass<REPLY_COVERAGE for x,_ in relevant):
        return False
    return (any(forcing(root,u) for u in pair)
            or any(pred is not None and forcing(x.board,ranked(legal_distribution(x.board,pred),1)[0])
                   for x,pred in relevant))

def aggregate(top,lines,preds,side):
    grouped={u:[] for u in top}
    for x,pred in zip(lines,preds,strict=True):
        grouped[x.root].append((x.weight,value(x.board,side,pred),x.covered_mass))
    scores={}
    for u,parts in grouped.items():
        if abs(sum(w for w,_,_ in parts)-1)>2e-6:raise ValueError("reply weights do not normalize")
        avg=sum(w*v for w,v,_ in parts)
        worst=min(v for _,v,_ in parts)
        scores[u]=unit_interval(.5+parts[0][2]*(.5*avg+.5*worst-.5),"adaptive score")
    return scores

def blend(shallow,deep):
    return {u:(1-DEEP_WEIGHT)*v+DEEP_WEIGHT*deep[u] for u,v in shallow.items()}

class AdaptivePolicy(ContinuationPolicy):
    def __init__(self,ref):
        super().__init__(ref,2)
        self.depth_counts=Counter()
        self.last_depth=2
        self.last_source="DSC_ADAPTIVE_2PLY"
        self.deep_overrides=0
        self.evaluated_boards=0
    def predict(self,boards):
        self.evaluated_boards+=sum(not b.is_game_over(claim_draw=True) for b in boards)
        return super().predict(boards)
    def advance(self,lines,preds):
        for _ in range(2):
            for x,pred in zip(lines,preds,strict=True):
                if pred is not None:
                    x.board=push(x.board,ranked(legal_distribution(x.board,pred),1)[0])
            preds=self.predict([x.board for x in lines])
        return preds
    def weights(self,b):
        if b.is_game_over(claim_draw=True):raise ValueError("terminal standalone position")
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
            coverage=unit_interval(mass,"adaptive reply coverage")
            if mass<=0:raise ValueError("zero reply coverage")
            for r in subset:lines.append(Line(u,replies[r]/mass,push(child,r),coverage))
        preds=self.predict([x.board for x in lines])
        s2=aggregate(top,lines,preds,b.turn)
        q2=corrected(p,s2)
        selected=q2
        depth=2
        if extend_allowed(b,q2,lines,preds):
            preds=self.advance(lines,preds)
            depth=4
            s4=aggregate(top,lines,preds,b.turn)
            q4=corrected(p,s4)
            if extend_allowed(b,q4,lines,preds):
                preds=self.advance(lines,preds)
                depth=6
                s6=aggregate(top,lines,preds,b.turn)
                q6=corrected(p,s6)
                if ranked(q4,1)==ranked(q6,1):
                    selected=corrected(p,blend(s2,{u:(s4[u]+s6[u])/2 for u in s2}))
            elif ranked(q2,1)==ranked(q4,1):
                selected=corrected(p,blend(s2,s4))
        self.decisions+=1
        self.last_depth=depth
        self.last_source=f"DSC_ADAPTIVE_{depth}PLY"
        self.depth_counts[depth]+=1
        self.deep_overrides+=int(ranked(q2,1)!=ranked(selected,1))
        return selected

class TalBook:
    def __init__(self,path="book-tal.json"):
        raw=Path(path).read_bytes()
        digest=hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
        if digest!=BOOK_BLOB:raise ValueError("unexpected historical Tal book")
        self.data=json.loads(raw)
        if set(self.data)!={"white","black"}:raise ValueError("unexpected Tal repertoire shape")
    def pick(self,b):
        if b.fullmove_number>12:return None
        entries=self.data["white" if b.turn else "black"].get(key(b),{})
        legal={m.uci() for m in b.legal_moves}
        usable={u:n for u,n in entries.items() if u in legal and isinstance(n,(int,float)) and n>0}
        return min(usable,key=lambda u:(-usable[u],u)) if usable else None

class PracticePolicy:
    def __init__(self,adaptive,book):
        self.adaptive,self.book=adaptive,book
        self.last_source="BOOK"
    def __call__(self,b,rng=None):
        u=self.book.pick(b)
        if u is not None:
            self.last_source="BOOK_TAL_HISTORICAL"
            return u
        u=self.adaptive(b)
        self.last_source=self.adaptive.last_source
        return u

def load(checkpoint_path,threads=2,mode="practice",style=False,book=False):
    if mode!="practice" or style or book:raise ValueError("isolated no-book arena control only")
    return AdaptivePolicy(foundation.load(checkpoint_path,"dsc-150m",threads=threads))

def load_practice(checkpoint_path,threads=2):
    return PracticePolicy(load(checkpoint_path,threads),TalBook())
