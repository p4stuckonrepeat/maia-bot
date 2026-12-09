"""Matched historical and tactical benchmark of fixed foundations.

Only previously published development games. Predictions frozen before referee
adjudication. Temporary move-level files stay on the runner; only aggregates
are uploaded. No fitted weights or production policy.
"""
from __future__ import annotations
import argparse, io, json, math, zipfile
from collections import defaultdict, Counter
from pathlib import Path
import chess
import chess.engine
import chess.pgn
import numpy as np
from tal.protocol import game_id
from research.v6_independent.split_guard import ARCHIVE,identify,games,digest
from research.v6_independent.foundation_loader import ARMS,load
from research.v6_tactical_dataset import adjudicate as adj

PUB="f5aa32979105d1cb2a2f5526dca16dc7e62c4cb97ef10bab4f9642548e1df634"
def read(path):return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
def write(path,obj):path.write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
def phase(b):return "endgame" if sum(p.piece_type in (2,3,4,5) for p in b.piece_map().values())<=6 else "middlegame"
def prepare(a):
    if digest(a.archive)!=ARCHIVE or digest(a.public)!=PUB:raise ValueError("source pin")
    old=read(a.public);new=read(a.expanded)
    if len(old)!=56 or len(new)!=332:raise ValueError("published fixture counts")
    panel=old+new
    allowed={r["game_id"] for r in old}
    if len(allowed)!=22 or any(r["split"]!="development" or r["game_id"] not in allowed for r in panel):raise ValueError("development-only restriction")
    known={}
    for r in panel:
        adj.validate(r);k=(r["game_id"],r["ply"])
        if k in known:raise ValueError("duplicate fixture")
        known[k]=r
    historical=[];seen=set();found=set()
    with zipfile.ZipFile(a.archive) as z:
        members=[p for p in z.infolist() if p.filename.lower().endswith(".pgn")]
        if len(members)!=1 or members[0].file_size>50_000_000:raise ValueError("unexpected archive")
        for g in games(io.StringIO(z.read(members[0]).decode("latin-1"))):
            info=identify(g)
            if info is None:continue
            gid=game_id(info)
            if gid not in allowed or gid in seen:continue
            if g.errors or g.headers["Result"] not in ("1-0","0-1","1/2-1/2") or g.board().fen()!=chess.STARTING_FEN:raise ValueError("invalid completed score")
            seen.add(gid);b=g.board()
            for m in g.mainline_moves():
                if b.turn==info["tal"] and b.ply()>=24 and b.legal_moves.count()>1:
                    k=(gid,b.ply());r=known.get(k)
                    if r:
                        if r["fen"]!=b.fen() or r["actual"]!=m.uci():raise ValueError("historical join mismatch")
                        found.add(k)
                    historical.append(dict(game=gid,ply=b.ply(),fen=b.fen(),history=[x.uci() for x in b.move_stack],actual=m.uci(),phase=phase(b),fixture=r))
                b.push(m)
            end=b.outcome(claim_draw=False)
            if end and end.result()!=g.headers["Result"]:raise ValueError("result mismatch")
    if seen!=allowed or found!=set(known):raise ValueError("missing public game/fixture")
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/"history.jsonl").write_text("".join(json.dumps(r,separators=(",",":"))+"\n" for r in historical))
    print("prepared",len(historical),"historical positions,",len(panel),"tactical cases",flush=True)
def board(r):
    b=chess.Board()
    for u in r["history"]:b.push_uci(u)
    if b.fen()!=r["fen"]:raise ValueError("causal history mismatch")
    return b
def score(a):
    p=load(a.checkpoint,a.arm,adapter_path=a.adapter)
    rows=read(a.history)
    with a.out.open("x") as f:
        for i,r in enumerate(rows):
            b=board(r)
            # Historical scores may legally continue after a claimable draw.
            # The practice wrapper terminates early on optional draw claims.
            probs=p.raw_probs(b) if a.arm==ARMS[0] else p.weights(b)
            if set(probs)!={m.uci() for m in b.legal_moves} or abs(sum(probs.values())-1)>2e-6 or any(not math.isfinite(v) or v<0 for v in probs.values()):raise ValueError(f"invalid legal distribution at row {i}: arm={a.arm}, support={len(probs)}, legal={b.legal_moves.count()}, mass={sum(probs.values())}, claimable_draw={b.can_claim_draw()}")
            order=sorted(probs,key=lambda u:(-probs[u],u));u=r["actual"]
            f.write(json.dumps(dict(game=r["game"],ply=r["ply"],pick=order[0],exact=int(order[0]==u),top8=int(u in order[:8]),nll=-math.log(max(probs[u],1e-37)),registered={x["move"]:probs[x["move"]] for x in r["fixture"]["alternatives"]} if r["fixture"] else {}),allow_nan=False)+"\n")
            if (i+1)%100==0:print(a.arm,i+1,len(rows),flush=True)
def ci(groups):
    v=np.asarray(groups,dtype=float)
    if not len(v):return None
    d=np.random.default_rng(20261209).integers(len(v),size=(4000,len(v)))
    s=v[d].sum(1);return np.quantile(s[s[:,1]>0,0]/s[s[:,1]>0,1],[.025,.975]).tolist()
def history_report(rows,picks):
    result={}
    for arm,ps in picks.items():
        cuts={}
        for tag in ("all","middlegame","endgame"):
            z=[p for r,p in zip(rows,ps,strict=True) if tag=="all" or r["phase"]==tag]
            cuts[tag]={"positions":len(z),"accuracy":sum(p["exact"] for p in z)/len(z) if z else None,"nll":sum(p["nll"] for p in z)/len(z) if z else None,"top8":sum(p["top8"] for p in z)/len(z) if z else None}
        for n in (3,5):
            windows=[ps[i:i+n] for i in range(len(ps)-n+1) if all(rows[i+j]["game"]==rows[i]["game"] and rows[i+j]["ply"]==rows[i]["ply"]+2*j for j in range(n))]
            cuts[f"streak_{n}"]={"windows":len(windows),"matches":sum(all(x["exact"] for x in w) for w in windows)}
        result[arm]=cuts
    paired={}
    for arm in ARMS[1:]:
        by=defaultdict(lambda:[0.,0.]);nll=defaultdict(lambda:[0.,0.])
        for r,a,b in zip(rows,picks[arm],picks[ARMS[0]],strict=True):
            by[r["game"]][0]+=a["exact"]-b["exact"];by[r["game"]][1]+=1
            nll[r["game"]][0]+=a["nll"]-b["nll"];nll[r["game"]][1]+=1
        paired[arm]={"exact_delta_game_ci95":ci(list(by.values())),"nll_delta_game_ci95":ci(list(nll.values()))}
    return {"arms":result,"paired_vs_maia":paired}
def judge(a):
    if digest(a.stockfish)!=adj.STOCKFISH_SHA:raise ValueError("referee digest")
    rows=read(a.history);picks={arm:read(a.scores/(arm+".jsonl")) for arm in ARMS}
    for arm,ps in picks.items():
        if [(p["game"],p["ply"]) for p in ps]!=[(r["game"],r["ply"]) for r in rows]:raise ValueError("frozen choices do not align")
    history=history_report(rows,picks)
    stats={arm:defaultdict(Counter) for arm in ARMS}
    diffs={arm:defaultdict(lambda:[0.,0.]) for arm in ARMS[1:]}
    with chess.engine.SimpleEngine.popen_uci(str(a.stockfish),timeout=30) as e:
        e.configure({"Threads":1,"Hash":16,"UCI_ShowWDL":False})
        count=0
        for i,r in enumerate(rows):
            fixture=r["fixture"]
            if not fixture:continue
            f,b=adj.validate(fixture)
            registered={x["move"]:x["kind"] for x in f["alternatives"]}
            alternatives=dict(registered)
            for arm,ps in picks.items():
                u=ps[i]["pick"]
                if u not in {m.uci() for m in b.legal_moves}:raise ValueError("illegal frozen pick")
                alternatives.setdefault(u,"frozen_model_pick")
            f["alternatives"]=[dict(move=u,kind=k) for u,k in alternatives.items()]
            j=adj.evaluate_case(e,f,b,(("low",12000,10),("high",60000,14)))["alternatives"]
            h=j[r["actual"]]
            neg=[u for u,k in registered.items() if k=="tempting_offer" and h["quality"]=="viable" and j[u]["label"]=="refuted_material_risk"]
            for arm,ps in picks.items():
                p=ps[i];v=j[p["pick"]]
                tags=["all",*fixture["tags"]]
                for tag in tags:
                    c=stats[arm][tag];c["positions"]+=1;c["historical_match"]+=p["exact"];c["viable"]+=int(v["quality"]=="viable");c["refuted"]+=int(v["quality"]=="refuted");c["uncertain"]+=int(v["quality"]=="uncertain");c["compensation_h6"]+=int(v["compensation_h6"]);c["refuted_material_risk"]+=int(v["label"]=="refuted_material_risk")
                    if neg:
                        c["hard_negative_cases"]+=1
                        c["hard_negative_preferences"]+=sum(float(p["registered"][r["actual"]]>p["registered"][u])+.5*float(p["registered"][r["actual"]]==p["registered"][u]) for u in neg)
                        c["hard_negative_pairs"]+=len(neg)
                if arm!=ARMS[0]:
                    d=diffs[arm][r["game"]];d[0]+=int(v["quality"]=="refuted")-int(j[picks[ARMS[0]][i]["pick"]]["quality"]=="refuted");d[1]+=1
            count+=1
            if count%25==0:print("adjudicated matched cases",count,flush=True)
    report={"scope":"matched public development only, no tuning","historical":history,"tactical_cases":count,
            "tactical":{arm:{k:dict(v) for k,v in tags.items()} for arm,tags in stats.items()},
            "refuted_rate_delta_vs_maia_game_ci95":{arm:ci(list(v.values())) for arm,v in diffs.items()},
            "limitations":["Same 22 previously exposed games; not new independent qualification.",
                           "No book, extra style weights, random sampling, or external engine in model decisions.",
                           "Maia native 2800/2600 Lichess conditioning and DSC official native defaults have different rating semantics.",
                           "Shared candidate union evaluated after all decisions frozen; finite referee bounds, not perfect tactical truth.",
                           "No claim of long-term compensation without sufficient verified examples."]}
    write(a.out,report);print(json.dumps(report,indent=2),flush=True)
def main():
    q=argparse.ArgumentParser(description=__doc__);sub=q.add_subparsers(dest="action",required=True)
    p=sub.add_parser("prepare")
    for k in ("archive","public","expanded","out"):p.add_argument("--"+k,type=Path,required=True)
    p=sub.add_parser("score");p.add_argument("--arm",choices=ARMS,required=True)
    for k in ("history","checkpoint","out"):p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--adapter",type=Path)
    p=sub.add_parser("judge")
    for k in ("history","scores","stockfish","out"):p.add_argument("--"+k,type=Path,required=True)
    a=q.parse_args();{"prepare":prepare,"score":score,"judge":judge}[a.action](a)
if __name__=="__main__":main()
