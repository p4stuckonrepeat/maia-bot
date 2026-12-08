"""Measure multi-turn structural proxies and curator selection on completed games."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path

import chess
import chess.pgn
import numpy as np

from research.unseen_benchmark import read_games, key, fingerprint, side_for
from research.v7_attack_motifs import COUNTS, game_rows

def write(path,data):
    with path.open("x") as f:json.dump(data,f,indent=2,allow_nan=False);f.write("\n")

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def analyze(g,player):
    side=side_for(g,player)
    rows=game_rows(g,side)
    frame=[r for r in rows if r["eligible"]]
    result=g.headers["Result"]
    outcome="unfinished" if result=="*" else "draw" if result=="1/2-1/2" else "win" if (result=="1-0")==side else "loss"
    n=[len(frame),*(sum(r[x] for r in frame) for x in COUNTS[1:-1]),
       sum(r["phase"]=="middlegame" and not r["forced"] and r["onset"] and r["future_plies"]<6 for r in rows)]
    early=[r for r in frame if r["ply"]<70]
    n25=[len(early),*(sum(r[x] for r in early) for x in COUNTS[1:-1]),0]
    strata=defaultdict(lambda:np.zeros(len(COUNTS),dtype=np.int64))
    for r in frame:
        p=r["pressure"]; m=r["material"]
        k=("ahead" if m>=2 else "behind" if m<=-2 else "balanced",
           "high" if p>=.25 else "low",
           "early" if r["ply"]<70 else "late",
           bool(side))
        strata[k]+=[1,*(int(r[x]) for x in COUNTS[1:-1]),0]
    return {"stats":n,"early_stats":n25,"strata":dict(strata),
       "outcome":outcome,"win":outcome=="win","ply":len(key(g)),"color":bool(side),
       "year":int(g.headers["Date"][:4]) if g.headers["Date"][:4].isdigit() else None,
       "group":(g.headers["Event"].casefold(),g.headers["Date"][:4],g.headers["Site"].casefold()),
       "hash":hashlib.sha256(" ".join(key(g)).encode()).hexdigest(),
       "median_onset_fullmove":float(np.median([r["ply"]//2+1 for r in frame if r["onset"]])) if any(r["onset"] for r in frame) else None}

def rates(counts):
    q=dict(zip(COUNTS,map(int,counts),strict=True))
    def ratio(a,b):return q[a]/q[b] if q[b] else None
    return {"counts":q,"onset_per_decision":ratio("onset","eligible"),
       "persistent_per_onset":ratio("persistent","onset"),
       "coherent_per_onset":ratio("coherent","onset"),
       "quiet_lead_per_onset":ratio("quiet_lead","onset"),
       "quiet_coherent_per_onset":ratio("quiet_coherent","onset"),
       "deficit_per_onset":ratio("deficit","onset"),
       "counterpressure_per_onset":ratio("counterpressure","onset")}

def tile(groups,n=3000):
    return np.random.default_rng(83).integers(len(groups),size=(n,len(groups)))

def summary(rows):
    a=np.asarray([r["stats"] for r in rows])
    est=rates(a.sum(0)); boot=a[tile(a)].sum(1)
    for k,i,j in [("onset",1,0),("persistent",2,1),("coherent",3,1),("quiet_coherent",5,1)]:
        use=boot[:,j]>0
        est[k+"_ci95"]=np.quantile(boot[use,i]/boot[use,j],[.025,.975]).tolist() if sum(use)>=100 else None
    return {"games":len(rows),"outcomes":dict(Counter(r["outcome"] for r in rows)),**est}

def match(show,pool):
    used=set(); groups=[]
    for r in show:
        proposal=[x for x in pool if x["hash"] not in used and x["year"] and r["year"] and
          x["outcome"]==r["outcome"] and x["color"]==r["color"] and
          abs(x["year"]-r["year"])<=8 and abs(x["ply"]-r["ply"])<=35]
        best=sorted(proposal,key=lambda x:(abs(x["year"]-r["year"]),abs(x["ply"]-r["ply"]),x["hash"]))[:5]
        if len(best)<3:continue
        groups.append((r,best));used.update(x["hash"] for x in best)
    if not groups:return None
    names={"onset":(1,0),"persistent":(2,1),"coherent":(3,1),"quiet_coherent":(5,1),"deficit":(6,1)}
    a=np.asarray([g[0]["stats"] for g in groups]); b=np.asarray([np.asarray([x["stats"] for x in g[1]]).sum(0) for g in groups])
    ids=tile(groups); aa=a[ids].sum(1);bb=b[ids].sum(1)
    out={}
    for n,(i,j) in names.items():
        ap,bp=a.sum(0),b.sum(0)
        use=(aa[:,j]>0)&(bb[:,j]>0)
        out[n]={"showcase_rate":float(ap[i]/ap[j]) if ap[j] else None,
            "matched_control_rate":float(bp[i]/bp[j]) if bp[j] else None,
            "difference_ci95":np.quantile(aa[use,i]/aa[use,j]-bb[use,i]/bb[use,j],[.025,.975]).tolist()
                 if sum(use)>=100 else None}
    return {"matched_showcases":len(groups),"controls":len(used),"showcase_counts":rates(a.sum(0)),
         "control_counts":rates(b.sum(0)),"contrasts":out,
         "rule":"Up to five unused same-color, same-result controls within 8 years and 35 plies, sorted by year, length, then score hash. Resample whole matched sets."}

def history(a):
    m=json.loads((a.data/"manifest.json").read_text())
    out={}; groups={}
    for n in ("train","dev","screen","showcase"):
        path=a.data/(n+".pgn")
        if n!="showcase" and digest(path)!=m["parts"][n]["pgn_sha256"]:raise ValueError("PGN fingerprint mismatch")
        groups[n]=[analyze(g,"Tal") for g in read_games(path)]
        out[n]=summary(groups[n]);print(n,out[n]["counts"],flush=True)
    broad=groups["train"]+groups["dev"]+groups["screen"]
    out["ordinary"]=summary(broad)
    out["showcase_matching"]=match(groups["showcase"],groups["train"]+groups["dev"])
    out["dense_training_targets"]={n:out["train"]["counts"][n] for n in COUNTS}
    out["notes"]=["Matched curator subset from public game identifiers only; the ambiguous Smyslov game was omitted, no annotations used.",
        "PGN results, actor and length are descriptive strata, not candidate features.",
        "Raw and game-cluster bootstrap intervals not adjusted for multiple comparisons, tiny curated sample.",
        "Unopened/protected reserve not used by this auditor."]
    write(a.output,out)

def load_generated(paths):
    games=[]
    for path in paths:
        with path.open() as f:
            while (g:=chess.pgn.read_game(f)) is not None:
                if g.errors:raise ValueError("malformed generated score")
                final=g.end().board().outcome(claim_draw=True)
                stated=g.headers["Result"]
                if stated!=(final.result() if final else "*"):raise ValueError("inconsistent game ending")
                o=g.headers["Event"].split(": ",1)[-1]
                row=analyze(g,"Tal research");row["opening"]=o
                games.append(row)
    if len({(x["opening"],x["color"]) for x in games})!=len(games):
        raise ValueError("duplicate opening/color fixture")
    return games

def merge(games):
    d=defaultdict(lambda:np.zeros(len(COUNTS),dtype=np.int64))
    for g in games:
        for k,r in g["strata"].items():d[k]+=r
    return d

def standardize(games,historical,minimum=5):
    hist=merge(historical); priors={n:merge(rows) for n,rows in games.items()}
    keys=sorted(k for k in hist if hist[k][0]>=minimum and all(v[k][0]>=minimum for v in priors.values()))
    arm={n:defaultdict(list) for n in games}
    for n,gs in games.items():
        for r in gs:arm[n][r["opening"]].append(r)
    opens=sorted(arm[next(iter(arm))])
    rng=np.random.default_rng(701)
    ids=rng.integers(len(opens),size=(1500,len(opens)))
    hist_den=sum(hist[k][0] for k in keys)
    def rate(own,i):
        if not hist_den:return None
        if any(own[k][0]==0 for k in keys):return None
        return float(sum(hist[k][0]*own[k][i]/own[k][0] for k in keys)/hist_den)
    out={}
    clusters={n:[merge(arm[n][o]) for o in opens] for n in games}
    def merge_clusters(v,s):
        d=defaultdict(lambda:np.zeros(len(COUNTS),dtype=np.int64))
        for i in s:
            for k,counts in v[i].items():d[k]+=counts
        return d
    for motif,j in (("onset",1),("persistent",2),("coherent",3),("quiet_coherent",5),("counterpressure",7)):
        ref=rate(hist,j)
        val={n:{"rate":rate(t,j),"opportunities":sum(int(t[k][0]) for k in keys)} for n,t in priors.items()}
        for n in val:
            if n=="greedy" or ref is None:continue
            ds=[]
            for sample in ids:
                a=rate(merge_clusters(clusters[n],sample),j)
                b=rate(merge_clusters(clusters["greedy"],sample),j)
                if a is not None and b is not None:ds.append([a-b,abs(a-ref)-abs(b-ref)])
            d=val[n];a=d["rate"];b=val["greedy"]["rate"]
            d.update(delta_vs_greedy=a-b,abs_gap_delta=abs(a-ref)-abs(b-ref),valid_draws=len(ds),
                 ci95_rate_and_absolute_gap=np.quantile(ds,[.025,.975],axis=0).T.tolist() if len(ds)>=400 else None)
        out[motif]={"historical_rate":ref,"hist_opportunities":int(hist_den),"arms":val}
    return {"shared_strata":[list(k) for k in keys],"motifs":out,
       "opening_clusters":len(opens),"minimum_per_stratum":minimum}

def rollout(a):
    games={"greedy":load_generated(a.greedy),"T045":load_generated([a.t45]),"T070":load_generated([a.t70])}
    keys=[{(x["opening"],x["color"]) for x in g} for g in games.values()]
    if any(x!=keys[0] for x in keys[1:]) or len(keys[0])!=24:raise ValueError("fixture mismatch")
    hist=[analyze(g,"Tal") for g in read_games(a.data/"screen.pgn")]
    separate={n:summary(g) for n,g in games.items()}
    with_sub={n:[x for x in g if x["outcome"]!="unfinished"] for n,g in games.items()}
    complete={n:{(x["opening"],x["color"]) for x in g} for n,g in with_sub.items()}
    shared=set.intersection(*complete.values())
    complete_pairs={o for o in {o for o,c in shared} if {c for o1,c in shared if o1==o}=={True,False}}
    sub={n:[x for x in g if (x["opening"],x["color"]) in shared and x["opening"] in complete_pairs]
         for n,g in with_sub.items()}
    out={"separate":separate,"historical":summary(hist),"conditioned_observed":standardize(games,hist),
         "fully_completed_common_games":len(shared),"complete_color_paired_families":len(complete_pairs)}
    if shared!=keys[0] and len(complete_pairs)>=4:out["conditioned_common_completed"]=standardize(sub,hist)
    write(a.output,out)

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("command",choices=("history","rollout"))
    for n in ("data","output"):q.add_argument("--"+n,type=Path,required=True)
    q.add_argument("--greedy",nargs="+",type=Path);q.add_argument("--t45",type=Path);q.add_argument("--t70",type=Path)
    a=q.parse_args()
    if a.command=="history":history(a)
    elif a.greedy and a.t45 and a.t70:rollout(a)
    else:q.error("rollout requires all three policies' PGNs")
if __name__=="__main__":main()
