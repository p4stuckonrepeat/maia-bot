"""Offline aggregate experiment on decision evidence in completed Tal PGNs.

No API changes, position service, external engine, or checkpoint release.
Compare fixed candidate sets, separating human move likelihood from native
value forecasts. A low model forecast is not proof of an unsound sacrifice.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import mean

import chess
import chess.pgn
import torch

from research.v6_decoding_audit import distribution, primary


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def completed_samples(path, per_split, positions):
    """Deterministic event/year/site split, no shared exact opening prefixes."""
    groups = {"fit": [], "dev": []}
    seen = set()
    with path.open(encoding="utf-8") as f:
        while g := chess.pgn.read_game(f):
            h = g.headers
            if g.errors or h.get("Result") not in {"1-0","0-1","1/2-1/2"}:
                continue
            names = [h[k].split(",")[0].strip().casefold() for k in ("White","Black")]
            if names.count("tal") != 1:
                continue
            moves = tuple(g.mainline_moves())
            gid = digest(" ".join(m.uci() for m in moves))
            if gid in seen:
                continue
            seen.add(gid)
            b = g.board()
            if b.fen() != chess.STARTING_FEN:
                continue
            side = names[0] == "tal"
            rows = []
            for m in moves:
                if b.turn == side and b.ply() >= 24 and b.legal_moves.count() > 2:
                    rows.append((b.copy(stack=True),m.uci()))
                b.push(m)
            end = b.outcome(claim_draw=False)
            if end and end.result() != h["Result"]:
                continue
            if len(rows) < positions:
                continue
            event = "|".join("".join(c for c in x.casefold() if c.isalnum())
                             for x in (h.get("Event",""),h.get("Site",""),h.get("Date","")[:4]))
            split = "fit" if int(digest(event)[:8],16)%2 == 0 else "dev"
            result = .5 if h["Result"]=="1/2-1/2" else float((h["Result"]=="1-0")==side)
            rows.sort(key=lambda x:digest(gid+":"+str(x[0].ply())))
            groups[split].append((gid,event,tuple(m.uci() for m in moves[:12]),rows[:positions],result))
    groups["fit"].sort(key=lambda x:x[0])
    groups["fit"] = groups["fit"][:per_split]
    prefixes = {x[2] for x in groups["fit"]}
    fens = {" ".join(b.fen().split()[:4]) for x in groups["fit"] for b,_ in x[3]}
    groups["dev"].sort(key=lambda x:x[0])
    groups["dev"] = [x for x in groups["dev"] if x[2] not in prefixes][:per_split]
    groups["dev"] = [(gid,e,p,[(b,u) for b,u in rows if " ".join(b.fen().split()[:4]) not in fens],result)
                     for gid,e,p,rows,result in groups["dev"]]
    if not groups["fit"] or not any(x[3] for x in groups["dev"]):
        raise ValueError("insufficient disjoint completed-game data")
    assert not ({x[1] for x in groups["fit"]} & {x[1] for x in groups["dev"]})
    return groups


def expected(wdl):
    if len(wdl)!=3 or any(not math.isfinite(float(x)) or x<0 for x in wdl) or abs(sum(wdl)-1000)>1:
        raise ValueError("invalid native permille WDL")
    return (wdl[0]+.5*wdl[1])/1000


def response_summary(api, board, candidate, root_color):
    """Limited opponent-policy forecast; not a minimax or tactical proof."""
    b=board.copy(stack=True)
    b.push(candidate["move"])
    end=b.outcome(claim_draw=False)
    if end:
        v=.5 if end.winner is None else float(end.winner==root_color)
        return v,v,1.0,False
    cfg=dict(api.DEFAULT_CFG, elo=api.DEFAULT_CFG["oppo_elo"],
             oppo_elo=api.DEFAULT_CFG["elo"])
    _, replies=api.choose_raw(b,cfg,candidates=4)
    if not replies:
        raise ValueError("empty nonterminal opponent policy")
    scores=[]
    mass=0.
    immediate_mate=False
    for r in replies:
        m=r["move"]
        if m not in b.legal_moves:
            raise ValueError("illegal opponent candidate")
        p=float(r["policy"])
        if not math.isfinite(p) or p<0:
            raise ValueError("invalid reply probability")
        child=b.copy(stack=True)
        child.push(m)
        end=child.outcome(claim_draw=False)
        if end:
            v=.5 if end.winner is None else float(end.winner==root_color)
            immediate_mate |= child.is_checkmate()
        else:
            # Maia candidate WDL is from the choosing side's perspective;
            # here that is the opponent, so reverse the expected score.
            v=1-expected(r["wdl"])
        scores.append((p,v))
        mass+=p
    if mass<=0 or mass>1.0001:
        raise ValueError("invalid opponent coverage")
    return min(v for _,v in scores),sum(p*v for p,v in scores)/mass,mass,immediate_mate


def collect(api, games, partition):
    records=[]
    skipped=0
    for gi,(gid,event,prefix,rows,result) in enumerate(games):
        for b,target in rows:
            entries=api.book["white" if b.turn else "black"].get(api.key(b),{})
            if any(u in {m.uci() for m in b.legal_moves} for u in entries):
                skipped+=1
                continue
            _,top=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
            base,styled=distribution(b,top,api)
            by={c["move"].uci():c for c in top}
            base_order=sorted(base,key=lambda u:(-base[u],u))
            style_order=sorted(styled,key=lambda u:(-styled[u],u))
            # The historical answer never influences the candidate set.
            moves=sorted(set(base_order[:3])|set(style_order[:3]))
            evidence=[]
            for u in moves:
                c=by[u]
                lower,avg,mass,mate=response_summary(api,b,c,b.turn)
                evidence.append([math.log(base[u]),math.log(styled[u]/base[u]),
                                 expected(c["wdl"]),lower,avg,mass,float(mate)])
            records.append(dict(game=gid,event=event,moves=moves,target=target,
                x=torch.tensor(evidence,dtype=torch.float64),result=result,
                top8_hit=target in base,base_top8=primary(base)==target,
                style_top8=primary(styled)==target))
        print(partition,"games",gi+1,"positions",len(records),flush=True)
    return records,skipped


def features(row, arm):
    x=row["x"]
    if arm=="style":
        return x[:,1:2]
    if arm=="value":
        return x[:,1:3]
    if arm=="reply":
        return x[:,1:5]
    raise ValueError("unknown experiment")


def fit(rows,arm):
    """Small regularized historical preference diagnostic, no exported weights.
    Equal game sampling is approximated by a fixed small anchor count.
    """
    eligible=[r for r in rows if r["target"] in r["moves"]]
    if len(eligible)<20:
        raise ValueError("insufficient in-shortlist historical decisions")
    width=features(eligible[0],arm).shape[1]
    w=torch.zeros(width,dtype=torch.float64,requires_grad=True)
    opt=torch.optim.LBFGS([w],max_iter=40,line_search_fn="strong_wolfe")
    def closure():
        opt.zero_grad()
        losses=[]
        for r in eligible:
            z=r["x"][:,0]+features(r,arm)@w
            losses.append(-z.log_softmax(0)[r["moves"].index(r["target"])])
        loss=torch.stack(losses).mean()+.10*w.square().sum()
        loss.backward()
        return loss
    opt.step(closure)
    return w.detach()


def score(rows, arm, w=None):
    hits=covered=mates=0
    losses=[]
    outcomes=[]
    reply_gaps=[]
    for r in rows:
        x=r["x"]
        if arm=="base":
            z=x[:,0]
        elif arm=="fixed_style":
            z=x[:,0]+x[:,1]
        else:
            z=x[:,0]+features(r,arm)@w
        i=int(z.argmax())
        hits+=int(r["moves"][i]==r["target"])
        mates+=int(x[i,6])
        reply_gaps.append(float(x[i,2]-x[i,3]))
        if r["target"] in r["moves"]:
            covered+=1
            j=r["moves"].index(r["target"])
            losses.append(float(-z.log_softmax(0)[j]))
            outcomes.append((float(x[j,2]),r["result"]))
    return dict(positions=len(rows),games=len({r["game"] for r in rows}),
                exact=hits,accuracy=hits/len(rows),coverage=covered,
                conditional_nll=mean(losses) if losses else None,
                sampled_reply_mates=mates,mean_native_reply_drop=mean(reply_gaps),
                historical_wdl_mse=mean((p-y)**2 for p,y in outcomes) if outcomes else None)


def run(a):
    from tal import v6_api as api
    groups=completed_samples(a.pgn,a.games,a.positions)
    train,skip_train=collect(api,groups["fit"],"fit")
    dev,skip_dev=collect(api,groups["dev"],"dev")
    if not train or not dev:
        raise ValueError("empty non-book split")
    report=dict(scope="aggregate historical diagnostic only; not a release or Elo benchmark",
        pgn_sha256=hashlib.sha256(a.pgn.read_bytes()).hexdigest(),
        train_positions=len(train),dev_positions=len(dev),
        train_games=len({r["game"] for r in train}),dev_games=len({r["game"] for r in dev}),
        skipped_book=[skip_train,skip_dev],
        dev_root_candidate_coverage=mean(r["top8_hit"] for r in dev),
        root_base_accuracy=mean(r["base_top8"] for r in dev),
        root_style_accuracy=mean(r["style_top8"] for r in dev),
        average_reply_policy_coverage=mean(float(r["x"][:,5].mean()) for r in dev),
        candidates={},
        notes=["Maia's WDL estimates are predicted human outcomes, not engine values.",
               "Opponent replies cover only a truncated policy; the minimum is not a tactical bound.",
               "Root opponent Elo is clamped by the existing wrapper on reply evaluation; conditioning differs.",
               "The fixed shortlist is the union of three policy and three style candidates.",
               "Upstream historical training overlap is unknown. No standalone improvement is inferred.",
               "No model weights are written or any API changed."])
    for arm in ("base","fixed_style","style","value","reply"):
        w=None if arm in ("base","fixed_style") else fit(train,arm)
        report["candidates"][arm]=score(dev,arm,w)
    a.out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,allow_nan=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pgn",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--games",type=int,default=32)
    p.add_argument("--positions",type=int,default=4)
    a=p.parse_args()
    if min(a.games,a.positions)<1 or any("reserve" in x.casefold() for x in a.pgn.resolve().parts):
        p.error("positive non-reserve completed-game sample required")
    run(a)


if __name__=="__main__":
    main()
