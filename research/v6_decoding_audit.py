"""Aggregate offline diagnostic of the inspected Maia/Tal v6 decoding.
Completed historical PGNs only. Does not launch or change an API, return
position recommendations, train a model, or use an external chess engine.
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


def distribution(board, candidates, api):
    legal = set(board.legal_moves)
    base, styled = {}, {}
    for c in candidates:
        m = c["move"]
        if m not in legal:
            continue
        u = m.uci()
        p = float(c["policy"]) + 1e-9
        if u in base or not math.isfinite(p) or p <= 0:
            raise ValueError("invalid candidate distribution")
        style = api.classical_score(board,m) + api.AGGRESSION*.35*api.tal_plan_score(board,m)
        base[u] = p
        styled[u] = p*math.exp(api.STYLE_STRENGTH*style)
    if not base:
        raise ValueError("no valid candidates")
    def norm(d):
        total = sum(d.values())
        if not math.isfinite(total) or total <= 0:
            raise ValueError("invalid normalization")
        return {k:v/total for k,v in d.items()}
    return norm(base),norm(styled)


def primary(d):
    return min(d,key=lambda u:(-d[u],u))


def repeat_disagreement(d):
    # Probability that two independent weighted draws differ, conditional
    # on the very same model output and style weights.
    return 1-sum(p*p for p in d.values())


def read_completed(path, games, positions):
    selected, seen = [], set()
    with path.open(encoding="utf-8") as f:
        while g := chess.pgn.read_game(f):
            if g.errors or g.headers.get("Result") not in {"1-0","0-1","1/2-1/2"}:
                continue
            names=[g.headers[k].split(",")[0].strip().casefold() for k in ("White","Black")]
            if names.count("tal")!=1:
                continue
            moves=tuple(g.mainline_moves())
            gid=hashlib.sha256(" ".join(m.uci() for m in moves).encode()).hexdigest()
            if gid in seen:
                continue
            seen.add(gid)
            b=g.board()
            if b.fen()!=chess.STARTING_FEN:
                continue
            rows=[]
            for m in moves:
                if b.turn==(names[0]=="tal") and b.ply()>=24 and b.legal_moves.count()>1:
                    rows.append((b.copy(stack=True),m.uci()))
                b.push(m)
            end=b.outcome(claim_draw=False)
            if end and end.result()!=g.headers["Result"]:
                continue
            if len(rows)>=positions:
                selected.append((gid,rows))
    selected.sort(key=lambda x:x[0])
    for gid,rows in selected[:games]:
        ordered=sorted(rows,key=lambda x:hashlib.sha256(f"{gid}:{x[0].ply()}".encode()).hexdigest())
        yield gid,ordered[:positions]


def audit(args):
    from tal import v6_api as api
    records=[]
    books=0
    repeats=[]
    for gid,rows in read_completed(args.pgn,args.games,args.positions):
        for b,target in rows:
            entries=api.book["white" if b.turn else "black"].get(api.key(b),{})
            if any(u in {m.uci() for m in b.legal_moves} for u in entries):
                books+=1
                continue
            _,top=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
            base,styled=distribution(b,top,api)
            actual,_,_=api.style_pick(b,top,completed_review=True)
            if actual.uci()!=primary(styled):
                raise ValueError("source deterministic decoding disagrees with audit")
            records.append(dict(game=gid,base_hit=int(primary(base)==target),
                style_hit=int(primary(styled)==target),
                sample_hit=styled.get(target,0.),base_sample_hit=base.get(target,0.),
                repeat_disagreement=repeat_disagreement(styled),
                max_probability=max(styled.values()),
                style_changes_top=int(primary(base)!=primary(styled)),
                target_in_candidates=int(target in base)))
            if len(records)%4==1:
                _,again=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
                _,other=distribution(b,again,api)
                repeats.append(dict(same_top=int(primary(styled)==primary(other)),
                    tv=.5*sum(abs(styled.get(u,0.)-other.get(u,0.)) for u in set(styled)|set(other))))
        print("completed games audited",len({r["game"] for r in records}),flush=True)
    if not records:
        raise ValueError("no non-book historical positions")
    metrics={k:mean(r[k] for r in records) for k in records[0] if k!="game"}
    report=dict(positions=len(records),games=len({r["game"] for r in records}),
        skipped_book=books,repeat_inference_positions=len(repeats),
        repeat_inference_same_top=mean(r["same_top"] for r in repeats),
        repeat_inference_mean_tv=mean(r["tv"] for r in repeats),
        metrics=metrics,config=api.DEFAULT_CFG,style_strength=api.STYLE_STRENGTH,
        aggression=api.AGGRESSION,candidates=api.STYLE_CANDIDATES,
        pgn_sha256=hashlib.sha256(args.pgn.read_bytes()).hexdigest(),
        note="Historical score imitation, not Elo or tactical soundness. Training overlap unknown. Source configuration, not verified deployed identity.")
    args.out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,allow_nan=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pgn",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--games",type=int,default=32)
    p.add_argument("--positions",type=int,default=6)
    args=p.parse_args()
    if min(args.games,args.positions)<1:
        p.error("positive sample sizes required")
    audit(args)


if __name__=="__main__":
    main()
