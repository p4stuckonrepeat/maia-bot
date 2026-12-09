"""Fixed-policy replication on previously non-reserve completed Tal scores.

Aggregate research only. No weights, move lists, serving code, or individual
position predictions are exported. No new selection policy is fitted.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import random
from statistics import mean

import chess
import chess.pgn
from research.v6_decoding_audit import distribution, primary, repeat_disagreement, read_completed
from research.v6_decision_evidence import completed_samples

RESULTS={"1-0","0-1","1/2-1/2"}


def gid(moves):
    return hashlib.sha256(" ".join(moves).encode()).hexdigest()


def event(g):
    h=g.headers
    return "|".join("".join(c for c in x.casefold() if c.isalnum())
                    for x in (h.get("Event",""),h.get("Site",""),h.get("Date","")[:4]))


def legacy(path):
    # Reconstruct the historical archive ordering in v7_attack_corpus.build,
    # whose first 464 scores were explicitly excluded from the sealed reserve.
    # No reserve PGN is opened or scored.
    indexed={}
    with path.open(encoding="utf-8") as f:
        while g:=chess.pgn.read_game(f):
            hits=sum("tal" in g.headers.get(k,"").casefold() for k in ("White","Black"))
            moves=tuple(m.uci() for m in g.mainline_moves())
            if hits!=1 or g.errors or g.headers["Result"] not in RESULTS or g.board().fen()!=chess.STARTING_FEN or not 20<=len(moves)<=240:
                continue
            end=g.end().board().outcome(claim_draw=False)
            if end and end.result()!=g.headers["Result"]:
                continue
            indexed.setdefault(moves,g)
    ordered=sorted(indexed)
    unique=[k for i,k in enumerate(ordered) if i+1==len(ordered) or ordered[i+1][:len(k)]!=k]
    if len(unique)!=2399:
        raise ValueError("archive ordering does not match published provenance")
    unique.sort(key=lambda k:hashlib.sha256(("tal-v5-pilot-83 "+" ".join(k)).encode()).hexdigest())
    return [(k,indexed[k]) for k in unique[:464]]


def select(path,limit):
    prior=set(g for g,_ in read_completed(path,32,6))
    # Reconstruct exactly the previous decision-evidence fit/dev sample.
    old=completed_samples(path,32,4)
    prior.update(x[0] for group in old.values() for x in group)
    prior_prefixes=set()
    prior_events=set()
    with path.open(encoding="utf-8") as f:
        while g:=chess.pgn.read_game(f):
            moves=tuple(m.uci() for m in g.mainline_moves())
            if gid(moves) in prior:
                prior_prefixes.add(moves[:12])
                prior_events.add(event(g))
    if not prior_events:
        raise ValueError("prior audit exclusion failed")
    eligible=[]
    for moves,g in legacy(path):
        ident=gid(moves)
        if ident in prior or moves[:12] in prior_prefixes or event(g) in prior_events:
            continue
        names=[g.headers[k].split(",")[0].strip().casefold() for k in ("White","Black")]
        if names.count("tal")!=1:
            continue
        b=g.board()
        rows=[]
        for m in g.mainline_moves():
            if b.turn==(names[0]=="tal") and b.ply()>=24 and b.legal_moves.count()>1:
                rows.append((b.copy(stack=True),m.uci()))
            b.push(m)
        if len(rows)<8:
            continue
        rows.sort(key=lambda x:gid((ident,str(x[0].ply()),"replication-20261209")))
        eligible.append((ident,event(g),rows[:8]))
    eligible.sort(key=lambda x:gid((x[0],"replication-20261209")))
    return eligible[:limit],len(prior),len(prior_events)


def interval(rows,delta,cluster,seed=20261209,reps=4000):
    groups=defaultdict(list)
    for row in rows:
        groups[row[cluster]].append(delta(row))
    values=[(sum(v),len(v)) for v in groups.values()]
    if len(values)<2:
        raise ValueError("insufficient clusters")
    rng=random.Random(seed)
    estimates=[]
    for _ in range(reps):
        sample=rng.choices(values,k=len(values))
        estimates.append(sum(x[0] for x in sample)/sum(x[1] for x in sample))
    estimates.sort()
    return {"estimate":mean(delta(r) for r in rows),
            "ci95":[estimates[int(.025*reps)],estimates[int(.975*reps)-1]],
            "clusters":len(values),"bootstrap_replicates":reps}


def audit(a):
    from tal import v6_api as api
    games,excluded,events=select(a.pgn,a.games)
    if len(games)<40:
        raise ValueError("not enough disjoint legacy games")
    rows=[]
    repeats=[]
    skipped=0
    for ident,group,anchors in games:
        for b,target in anchors:
            entries=api.book["white" if b.turn else "black"].get(api.key(b),{})
            if any(u in {m.uci() for m in b.legal_moves} for u in entries):
                skipped+=1
                continue
            _,top=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
            base,styled=distribution(b,top,api)
            rows.append(dict(game=ident,event=group,native=float(primary(base)==target),
                style=float(primary(styled)==target),sample=styled.get(target,0.),
                native_sample=base.get(target,0.),coverage=float(target in base),
                disagreement=repeat_disagreement(styled)))
            if len(rows)%8==1:
                _,again=api.choose_raw(b,api.DEFAULT_CFG,candidates=api.STYLE_CANDIDATES)
                b2,s2=distribution(b,again,api)
                repeats.append(max(abs(styled.get(u,0.)-s2.get(u,0.)) for u in set(styled)|set(s2)))
        print("games",len({r["game"] for r in rows}),"positions",len(rows),flush=True)
    if len(rows)<250 or len({r["game"] for r in rows})<40:
        raise ValueError("insufficient replication coverage")
    deltas={"native_minus_styled_sampling":lambda r:r["native"]-r["sample"],
            "native_minus_fixed_style":lambda r:r["native"]-r["style"]}
    effects={k:{c:interval(rows,fn,c) for c in ("game","event")} for k,fn in deltas.items()}
    report=dict(scope="fixed-policy historical replication, not Elo or tactical strength",
        positions=len(rows),games=len({r["game"] for r in rows}),events=len({r["event"] for r in rows}),
        excluded_prior_games=excluded,excluded_prior_events=events,skipped_book=skipped,
        metrics={k:mean(r[k] for r in rows) for k in ("native","style","sample","native_sample","coverage","disagreement")},
        repeat_count=len(repeats),repeat_max_probability_change=max(repeats),
        effects=effects,
        replication_gate=all(effects["native_minus_styled_sampling"][c]["ci95"][0]>0 for c in ("game","event")),
        pgn_sha256=hashlib.sha256(a.pgn.read_bytes()).hexdigest(),
        notes=["Expected sampling accuracy is analytic, not a single lucky simulation.",
               "Games and normalized event groups are disjoint from prior Maia diagnostic selections.",
               "Uses only the 464 legacy scores excluded from the ChessDS reserve. Upstream Maia training overlap is unknown.",
               "No weights, serving code or individual recommendations exported. No standalone improvement inferred."])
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
    audit(a)


if __name__=="__main__":
    main()
