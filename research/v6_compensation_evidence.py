"""Offline compensation evidence ablation on completed historical Tal games.

No deployed selector, service, weight export, or per-position recommendations.
Measure whether pressure accompanying material exposure predicts historical
preferences beyond the original policy and native reply-value forecasts.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

import chess
import torch

from research.v6_decoding_audit import distribution, primary
from research.v6_decoding_replication import select, interval
from research.v6_decision_evidence import expected

VALUES={chess.PAWN:1,chess.KNIGHT:3,chess.BISHOP:3,chess.ROOK:5,chess.QUEEN:9,chess.KING:0}
ARMS=("native","style","value","reply","compensation")


def balance(board,side):
    return sum(VALUES[p.piece_type]*(1 if p.color==side else -1)
               for p in board.piece_map().values())


def pressure(board,side):
    king=board.king(not side)
    if king is None:
        raise ValueError("missing king")
    zone=chess.SquareSet(chess.BB_KING_ATTACKS[king]|chess.BB_SQUARES[king])
    # Geometric pressure proxy, not a proof of an attack.
    attackers=set().union(*(set(board.attackers(side,s)) for s in zone))
    attacks=sum(len(board.attackers(side,s)) for s in zone)
    return len(attackers),attacks


def state_delta(before,after,side):
    exposure=max(0.,balance(before,side)-balance(after,side))
    attack=pressure(after,side)[1]-pressure(before,side)[1]
    defense=pressure(after,not side)[1]-pressure(before,not side)[1]
    return exposure,attack,defense


def evidence(api,b,c):
    side=b.turn
    child=b.copy(stack=True)
    child.push(c["move"])
    end=child.outcome(claim_draw=False)
    if end:
        v=.5 if end.winner is None else float(end.winner==side)
        ex,att,defense=state_delta(b,child,side)
        return [v,v,v,1.,ex,att,defense,ex*max(att,0.),float(ex>=2)]
    cfg=dict(api.DEFAULT_CFG,elo=api.DEFAULT_CFG["oppo_elo"],oppo_elo=api.DEFAULT_CFG["elo"])
    _,replies=api.choose_raw(child,cfg,candidates=4)
    if not replies:
        raise ValueError("no nonterminal reply candidates")
    rows=[]
    for r in replies:
        if r["move"] not in child.legal_moves:
            raise ValueError("illegal reply")
        q=child.copy(stack=True);q.push(r["move"])
        end=q.outcome(claim_draw=False)
        v=(.5 if end.winner is None else float(end.winner==side)) if end else 1-expected(r["wdl"])
        ex,att,defense=state_delta(b,q,side)
        p=float(r["policy"])
        if not math.isfinite(p) or p<0:
            raise ValueError("invalid reply probability")
        rows.append((p,v,ex,att,defense))
    mass=sum(x[0] for x in rows)
    if not 0<mass<=1.0001:
        raise ValueError("invalid reply mass")
    avg=lambda fn:sum(p*fn(v,ex,att,d) for p,v,ex,att,d in rows)/mass
    return [expected(c["wdl"]),min(x[1] for x in rows),avg(lambda v,ex,att,d:v),mass,
            avg(lambda v,ex,att,d:ex),avg(lambda v,ex,att,d:att),
            avg(lambda v,ex,att,d:d),avg(lambda v,ex,att,d:ex*max(att,0.)),
            avg(lambda v,ex,att,d:float(ex>=2))]


def partition(games):
    # No game or normalized event can appear on both sides.
    out={"fit":[],"dev":[]}
    for ident,event,rows in games:
        bit=int(hashlib.sha256(("compensation-v1:"+event).encode()).hexdigest()[:8],16)%3
        out["dev" if bit==0 else "fit"].append((ident,event,rows))
    train_fen={" ".join(b.fen().split()[:4]) for _,_,rows in out["fit"] for b,_ in rows}
    out["dev"]=[(i,e,[(b,u) for b,u in rows if " ".join(b.fen().split()[:4]) not in train_fen])
                for i,e,rows in out["dev"]]
    if min(len(x) for x in out.values())<12:
        raise ValueError("insufficient event-separated games")
    return out


def collect(api,games,label):
    records=[]
    for gi,(ident,event,anchors) in enumerate(games):
        for b,target in anchors:
            entries=api.book["white" if b.turn else "black"].get(api.key(b),{})
            if any(u in {m.uci() for m in b.legal_moves} for u in entries):
                continue
            _,top=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
            native,styled=distribution(b,top,api)
            by={c["move"].uci():c for c in top}
            # Fixed shortlist independent of the recorded move.
            order=lambda d:sorted(d,key=lambda u:(-d[u],u))[:3]
            moves=sorted(set(order(native))|set(order(styled)))
            x=[]
            for u in moves:
                x.append([math.log(native[u]),math.log(styled[u]/native[u]),*evidence(api,b,by[u])])
            x=torch.tensor(x,dtype=torch.float64)
            if not torch.isfinite(x).all():
                raise ValueError("nonfinite evidence")
            j=moves.index(target) if target in moves else -1
            records.append(dict(game=ident,event=event,x=x,y=j,
                full_native=int(primary(native)==target),
                full_style=int(primary(styled)==target),
                risk=bool(j>=0 and x[j,10]>=.20)))
        print(label,gi+1,len(games),"positions",len(records),flush=True)
    return records


def features(x,arm):
    if arm=="style":return x[:,1:2]
    if arm=="value":return x[:,1:3]
    if arm=="reply":return x[:,1:5]
    if arm=="compensation":
        # Bounded physical proxies on common scales. Separate exposure from
        # pressure and their interaction; do not call a material loss unsound.
        return torch.cat((x[:,1:5],x[:,6:10].clamp(-12.,12.)/6.,x[:,10:11]),1)
    raise ValueError("unknown feature family")


def fit(rows,arm):
    eligible=[r for r in rows if r["y"]>=0]
    if len(eligible)<60:
        raise ValueError("insufficient historical support")
    w=torch.zeros(features(eligible[0]["x"],arm).shape[1],dtype=torch.float64,requires_grad=True)
    opt=torch.optim.LBFGS([w],max_iter=40,line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        losses=[-(r["x"][:,0]+features(r["x"],arm)@w).log_softmax(0)[r["y"]]
                for r in eligible]
        loss=torch.stack(losses).mean()+.10*w.square().sum()
        loss.backward();return loss
    opt.step(closure)
    return w.detach()


def evaluate(rows,arm,w):
    out=[]
    for r in rows:
        x=r["x"]
        z=x[:,0] if arm=="native" else x[:,0]+features(x,arm)@w
        y=r["y"]
        out.append(dict(game=r["game"],event=r["event"],risk=r["risk"],
            hit=int(int(z.argmax())==y),covered=y>=0,
            nll=float(-z.log_softmax(0)[y]) if y>=0 else None))
    return out


def metrics(rows):
    risk=[r for r in rows if r["risk"]]
    covered=[r for r in rows if r["covered"]]
    return dict(positions=len(rows),games=len({r["game"] for r in rows}),
        coverage=len(covered),accuracy=mean(r["hit"] for r in rows),
        conditional_nll=mean(r["nll"] for r in covered),
        exposure_positions=len(risk),exposure_games=len({r["game"] for r in risk}),
        exposure_accuracy=mean(r["hit"] for r in risk) if risk else None)


def run(a):
    from tal import v6_api as api
    games,excluded,events=select(a.pgn,a.games)
    groups=partition(games)
    tr=collect(api,groups["fit"],"fit")
    dv=collect(api,groups["dev"],"dev")
    if len(dv)<100:
        raise ValueError("insufficient development positions")
    results={arm:evaluate(dv,arm,None if arm=="native" else fit(tr,arm)) for arm in ARMS}
    paired=[dict(game=r["game"],event=r["event"],
                 delta=c["hit"]-b["hit"])
            for r,c,b in zip(dv,results["compensation"],results["reply"],strict=True)]
    effects={cluster:interval(paired,lambda x:x["delta"],cluster) for cluster in ("game","event")}
    report=dict(scope="historical preference ablation; not a validated tactical evaluator",
        train_positions=len(tr),dev_positions=len(dv),
        train_exposure=sum(r["risk"] for r in tr),
        full_native_accuracy=mean(r["full_native"] for r in dv),
        full_style_accuracy=mean(r["full_style"] for r in dv),
        candidates={arm:metrics(rows) for arm,rows in results.items()},
        compensation_minus_reply=effects,
        exposure_gate=metrics(results["compensation"])["exposure_positions"]>=25,
        notes=["Only completed historical games. Fixed shortlist and event-separated fit/development.",
               "Exposure is expected material loss across four likely replies, not a certified sacrifice.",
               "King-zone attack counts do not establish tactical soundness or compensation.",
               "No claim of strength or Elo. Legacy archive can overlap upstream training or other experiments.",
               "No checkpoint, move scores, or runtime selection changes exported."],
        pgn_sha256=hashlib.sha256(a.pgn.read_bytes()).hexdigest())
    a.out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,allow_nan=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pgn",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--games",type=int,default=128)
    a=p.parse_args()
    if not 40<=a.games<=464 or any("reserve" in x.casefold() for x in a.pgn.resolve().parts):
        p.error("bounded legacy non-reserve study required")
    run(a)


if __name__=="__main__":
    main()
