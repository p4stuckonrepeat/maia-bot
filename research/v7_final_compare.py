"""Align policy research picks and posterior metrics without accessing reserve."""
from collections import defaultdict
import argparse
import hashlib
import json
from pathlib import Path

import chess
import numpy as np
from research.unseen_benchmark import phase
from research.strategic_pilot import king_pressure,material
from research.v6_historical_calibration import features, coordinated

BASE="foundation_logits"

def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def load(p):
    if any("reserve" in x.casefold() for x in p.parts):raise ValueError("reserve disabled")
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]

def keyed(rows):
    d={(str(r["game_id"]),int(r["ply"])):r for r in rows}
    if not d or len(d)!=len(rows):raise ValueError("invalid row join keys")
    return d

def interval(a,b):
    if a.shape!=b.shape:raise ValueError("unmatched game bootstrap")
    ids=np.random.default_rng(83).integers(len(a),size=(3000,len(a)))
    a=a[ids].sum(1);b=b[ids].sum(1); keep=(a[:,1]>0)&(b[:,1]>0)
    if keep.sum()<100:return None
    d=a[keep,0]/a[keep,1]-b[keep,0]/b[keep,1]
    return np.quantile(d,[.025,.975]).tolist()

def reports(rows,pred,probs):
    order=list(pred)
    groups=defaultdict(list)
    for i,r in enumerate(rows):groups[str(r["game_id"])].append(i)
    arm={n:defaultdict(list) for n in order}
    names=("all","late","middlegame","in_check","endgame","three","five","pressure","quiet_pressure","exposure")
    for g,ids in groups.items():
        local={n:{k:np.zeros(6) for k in names} for n in order}
        streak={n:[] for n in order}
        for i in sorted(ids,key=lambda i:rows[i]["ply"]):
            r=rows[i]; move=r["actual"]; b=chess.Board(r["fen"])
            ph=phase(b); late=ph!="opening"
            legal={m.uci() for m in b.legal_moves}
            if set(r["moves"])!=legal or move not in legal:raise ValueError("invalid screen legal list")
            tags=["all"]
            if late:tags.append("late")
            if ph in ("middlegame","endgame"):tags.append(ph)
            if b.is_check():tags.append("in_check")
            scope=ph=="middlegame" and not b.is_check()
            geom={}
            if scope:
                c=b.turn;p=king_pressure(b,c);m=material(b,c)-material(b,not c);q=coordinated(b,c)
                for u in set([move,*[pred[k][i] for k in order]]):
                    f=features(b,chess.Move.from_uci(u),m,p,q)
                    geom[u]=(bool(f[2]),bool(f[3]),bool(f[4]))
            for n in order:
                pick=pred[n][i]
                if pick not in legal:raise ValueError("prediction outside legal set")
                hit=int(pick==move)
                true_nll=probs[n][i] if n in probs else None
                for p in tags:local[n][p]+=[hit,1,true_nll or 0.,int(true_nll is not None),0.,0.]
                if scope:
                    for m,k in enumerate(("pressure","quiet_pressure","exposure")):
                        x,z=geom[pick][m],geom[move][m]
                        local[n][k]+=[int(x and z),1,int(x and not z),int(z),int(x),int(not x and not z)]
                streak[n].append((r["ply"],late,hit))
        for n in order:
            seq=streak[n]
            for length,name in ((3,"three"),(5,"five")):
                for i in range(len(seq)-length+1):
                    w=seq[i:i+length]
                    if all(v[1] for v in w) and all(a[0]+2==b[0] for a,b in zip(w,w[1:])):
                        local[n][name][:2]+=[int(all(v[2] for v in w)),1]
            for m in names:arm[n][m].append(local[n][m])
    out={}
    for n,stats in arm.items():
        win={}
        for m,v in stats.items():
            a=np.asarray(v);base=np.asarray(arm[BASE][m]); h,den,nll,nprob,e,f=a.sum(0)
            if m in ("pressure","quiet_pressure","exposure"):
                win[m]={"joint_historical_and_candidate":int(h),"eligible_middlegame_positions":int(den),
                    "false_positives":int(nll),"historical_positive":int(nprob),
                    "chosen_positive":int(e),"joint_declined":int(f)}
                continue
            d={"n":int(den),"hits":int(h),"exact":float(h/den) if den else None,
               "nll":float(nll/nprob) if nprob else None}
            if n!=BASE:
                d["accuracy_delta95"]=interval(a[:,:2],base[:,:2])
                if nprob==den and den and base[:,3].sum()==den:
                    d["nll_delta95"]=interval(a[:,[2,3]],base[:,[2,3]])
            win[m]=d
        win["changed_vs_frozen"]=sum(a!=b for a,b in zip(pred[n],pred[BASE],strict=True))
        out[n]=win
    return out

def choices(rows):
    score_keys=[k for k in rows[0] if k.endswith("_logits") and all(k in r for r in rows)]
    if BASE not in score_keys:raise ValueError("missing frozen official reference")
    picks=defaultdict(list);nll=defaultdict(list)
    for r in rows:
        i=r["moves"].index(r["actual"])
        for n in score_keys:
            s=np.asarray(r[n],float)
            if len(s)!=len(r["moves"]) or not np.isfinite(s).all():raise ValueError("invalid frozen distributions")
            p=s-np.logaddexp.reduce(s)
            picks[n].append(r["moves"][int(p.argmax())]);nll[n].append(-float(p[i]))
    return picks,nll

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("references","sequence","output"):a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--alternate",type=Path)
    p=a.parse_args()
    base=load(p.references); d=keyed(base)
    if p.alternate:
        e=keyed(load(p.alternate))
        if set(d)!=set(e):raise ValueError("alternate references must cover all the exact same turns")
        for k,r in d.items():
            alt=e[k]
            if any(r[x]!=alt[x] for x in ("moves","fen","actual")):raise ValueError("alternate support mismatch")
            r.update({k:v for k,v in alt.items() if k.endswith("_logits")})
    sr=json.loads(p.sequence.read_text())
    part=sr["rows"]["screen"]; rows=[]
    for r in part:
        q=d[str(r["game"]),int(r["ply"])]
        if (r["fen"],r["target"],r["moves"])!=(q["fen"],q["actual"],q["moves"]):
            raise ValueError("sequence and reference FEN/legal/target join mismatch")
        rows.append(q)
    pa,pb=choices(rows)
    for n in part[0]["picks"]:
        if n=="frozen":
            if [r["picks"][n] for r in part]!=pa[BASE]:raise ValueError("unexpected frozen top-order mismatch")
            continue
        pa[n]=[r["picks"][n] for r in part]
        # Only use probabilities actually exported by the run, never infer from picks.
        if all(n in r.get("target_logp",{}) for r in part):
            pb[n]=[-r["target_logp"][n] for r in part]
    out={"full_screen":reports(base,*choices(base)),"paired_window_screen":reports(rows,pa,pb),
      "window_n":len(rows),"screen_n":len(base),"freeze_source":sha(p.sequence),
      "references_sha256":sha(p.references),"alternate_sha256":sha(p.alternate) if p.alternate else None,
      "limits":["Each comparison uses identical legal boards and targets; full screen and fixed windows are distinct scopes.",
          "Pressure/quiet/exposure proxies on same positions do not prove initiative, soundness, or restraint intentions.",
          "No final reserve or deployment."]}
    with p.output.open("x") as f:json.dump(out,f,indent=2,allow_nan=False);f.write("\n")
if __name__=="__main__":main()
