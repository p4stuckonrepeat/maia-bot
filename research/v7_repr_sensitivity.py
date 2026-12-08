"""Offline-only sensitivity audit of retrospective pressure labels; sealed reserve excluded."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path

import chess
import numpy as np

from research.unseen_benchmark import read_games, phase, side_for
from research.v7_attack_motifs import carry_ids, zone_units, mat

PARTS=("train","dev","screen")
EPS=1e-8

@dataclass(frozen=True)
class Definition:
    horizon:int=3
    onset:float=.10
    retention:float=.075
    boundary:str="all_replies"
    identity:str="same_physical_piece"
    pin_aware:bool=True
    new_piece:bool=True
    min_units:int=2

BASE = Definition()
DEFS = {
    "baseline": BASE,
    "two_replies": replace(BASE,horizon=2),
    "four_replies": replace(BASE,horizon=4),
    "onset_005": replace(BASE,onset=.05),
    "onset_015": replace(BASE,onset=.15),
    "retention_005": replace(BASE,retention=.05),
    "retention_010": replace(BASE,retention=.10),
    "terminal_reply_only": replace(BASE,boundary="last_reply"),
    "identity_new_piece_only": replace(BASE,identity="same_new_piece"),
    "identity_type_only": replace(BASE,identity="same_piece_type"),
    "no_identity": replace(BASE,identity="ignore"),
    "no_new_onset_piece": replace(BASE,new_piece=False),
    "geometric_pins_ignored": replace(BASE,pin_aware=False),
}
NAMES=tuple(DEFS)
# Values: eligible, onset, persistence, coherent, quiet lead, quiet coherence.
CORE=("eligible","onset","persistent","coherent","quiet_lead","quiet_coherent")
CENSOR=("all_onsets","observed_onsets","censored_onsets","forced_failure_before_end",
        "unknown_persistence","unknown_coherence","unknown_quiet_coherence",
        "short_onsets_win","short_onsets_draw","short_onsets_loss","short_onsets_unfinished",
        "short_onsets_actual_checkmate_win","known_persistent","known_coherent","known_quiet_coherent")
DISAGREE_LABELS=("onset","persistent","coherent","quiet_coherent")

def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def geometric(board,side,ids):
    king=board.king(not side)
    if king is None:return 0.,frozenset()
    zone=chess.BB_KING_ATTACKS[king]|chess.BB_SQUARES[king]
    hits=0;pieces=set()
    for sq in chess.scan_forward(zone):
        attacked=board.attackers_mask(side,sq)&board.occupied_co[side]&~board.kings
        hits+=attacked.bit_count()
        pieces.update(ids[p] for p in chess.scan_forward(attacked))
    return hits/20.,frozenset(pieces)

def snap(board,side,ids):
    p,u=zone_units(board,side,ids)
    g,v=geometric(board,side,ids)
    types={ids[s]:pc.piece_type for s,pc in board.piece_map().items() if pc.color==side}
    return p,u,g,v,types

def traces(game):
    b=game.board()
    ids={s:s for s in b.piece_map()}
    rows=[];states={chess.WHITE:[],chess.BLACK:[]}
    quiet={}
    for i,move in enumerate(game.mainline_moves()):
        if move not in b.legal_moves:
            raise ValueError("illegal game move")
        for c in chess.COLORS:
            states[c].append(snap(b,c,ids))
        c=b.turn
        # Phase5 exact quiet definition counts nonchecking, noncapturing promotions.
        # Kept as baseline so sensitivity does not silently alter multiple criteria.
        quiet[c,i]=not(b.gives_check(move) or b.is_capture(move))
        if phase(b)=="middlegame" and not b.is_check() and b.legal_moves.count()>1:
            rows.append((c,i,mat(b,c)))
        carry_ids(b,move,ids)
        b.push(move)
    for c in chess.COLORS:
        states[c].append(snap(b,c,ids))
    outcome=b.outcome(claim_draw=False)
    return rows,states,quiet,outcome

def fields(s,d):
    return s[:2] if d.pin_aware else s[2:4]

def label(i,seq,quiet,d):
    before,old=fields(seq[i],d)
    after,new=fields(seq[i+1],d)
    onset=after-before>=d.onset-EPS and len(new)>=d.min_units and (not d.new_piece or bool(new-old))
    quiet_lead=False
    if onset and i>=2 and quiet.get(i-2,False):
        p,a=fields(seq[i-2],d);q,b=fields(seq[i-1],d)
        quiet_lead=q-p>=.05-EPS or bool(b-a)
    observed=len(seq)-1-i>=2*d.horizon
    if not onset:
        return (False,False,False,False),observed,False,False,False,False
    ids=new
    if d.identity=="same_new_piece":
        ids=new-old
    if d.identity=="same_piece_type":
        ids={seq[i+1][4][u] for u in new}
    surviv=True
    for j in range(1,d.horizon+1):
        if i+2*j>=len(seq):break
        row=seq[i+2*j]
        p,units=fields(row,d)
        if d.boundary=="all_replies" or j==d.horizon:
            surviv &= p>=before+d.retention-EPS
        if d.identity=="same_piece_type":
            units={row[4][u] for u in units}
        if d.identity!="ignore": ids=ids.intersection(units)
    coherent=surviv and (d.identity=="ignore" or bool(ids))
    return (bool(onset),bool(observed and surviv),bool(observed and coherent),bool(observed and coherent and quiet_lead)),observed,quiet_lead,not surviv,bool(not observed and surviv),bool(not observed and coherent)

def role_outcome(g,actor):
    r=g.headers["Result"]
    return "unfinished" if r=="*" else "draw" if r=="1/2-1/2" else "win" if (r=="1-0")==actor else "loss"

def score(game, focal):
    rows,states,quiet,end=traces(game)
    all_seen=np.zeros((2,len(DEFS),len(CORE)),dtype=np.int32)
    common=all_seen.copy()
    censor=np.zeros((2,len(DEFS),len(CENSOR)),dtype=np.int32)
    disagree=np.zeros((2,len(DEFS),len(DISAGREE_LABELS),2),dtype=np.int32)
    own=np.zeros((2,len(DEFS),len(CORE)),dtype=np.int32)
    causal_strata=defaultdict(lambda:np.zeros((2,len(DEFS),len(CORE)),dtype=np.int32))
    matches={}
    for c,seq in states.items():
        prev={i:q for (s,i),q in quiet.items() if s==c}
        for player,i,m in rows:
            if player!=c:continue
            r=int(player!=focal)
            common_horizon=len(seq)-1-i>=8
            results=[label(i,seq,prev,d) for d in DEFS.values()]
            for j,(labels,observed,lead,failed,unknown,unknown_id) in enumerate(results):
                onset,persistent,coherent,quiet_coherent=labels
                vector=[1,onset,persistent,coherent,lead,quiet_coherent]
                # All played decisions include short endings in the onset denominator.
                all_seen[r,j]+=vector
                if observed:own[r,j]+=vector
                if common_horizon:
                    common[r,j]+=vector
                    b=results[0][0]
                    for k,(old,new) in enumerate(zip(b,labels)):
                        disagree[r,j,k,0]+=bool(not old and new)
                        disagree[r,j,k,1]+=bool(old and not new)
                    k=(bool(player),"ahead" if m>=2 else "behind" if m<=-2 else "balanced",
                       seq[i][0]>=.25,i<70)
                    causal_strata[k][r,j]+=vector
                if not onset:continue
                q=censor[r,j]
                q[0]+=1;q[1]+=observed;q[2]+=not observed;q[3]+=not observed and failed
                q[4]+=unknown;q[5]+=unknown_id;q[6]+=unknown_id and lead
                q[12]+=persistent;q[13]+=coherent;q[14]+=quiet_coherent
                if not observed:
                    o=role_outcome(game,player)
                    q[7+("win","draw","loss","unfinished").index(o)]+=1
                    q[11]+=bool(end and end.winner==player and end.termination==chess.Termination.CHECKMATE)
            if common_horizon and results[0][0]!=results[-1][0]:
                op="pin_filter_activated" if seq[i][0]!=seq[i][2] or seq[i+1][0]!=seq[i+1][2] else "later_pin_filter_activated"
                matches[op]=matches.get(op,0)+1
    return dict(common=common,own=own,all_seen=all_seen,censor=censor,disagree=disagree,
                strata=dict(causal_strata),pin_context_counts=matches)

def dview(tab):
    return dict(zip(CORE,map(int,tab),strict=True))

def cview(tab):
    q=dict(zip(CENSOR,map(int,tab),strict=True))
    def rng(d,n):
        return [q[d]/q["all_onsets"], (q[d]+q[n])/q["all_onsets"]] if q["all_onsets"] else None
    q["persistence_sharp_bounds"]=rng("known_persistent","unknown_persistence")
    q["coherence_sharp_bounds"]=rng("known_coherent","unknown_coherence")
    q["quiet_coherence_sharp_bounds"]=rng("known_quiet_coherent","unknown_quiet_coherence")
    return q

RATES={"onset":(1,0),"persistence":(2,1),"coherence":(3,1),"quiet_coherence":(5,1)}
def safe(n,d):
    return np.divide(n,d,out=np.full(np.broadcast(n,d).shape,np.nan),where=d>0)
def ci(xs,min_valid=100):
    q=np.asarray(xs)
    v=q[np.isfinite(q)]
    return np.quantile(v,[.025,.975]).tolist() if len(v)>=min_valid else None

def analyze(records,reps,seed):
    matrices={x:np.stack([r[x] for r in records]) for x in ("common","own","all_seen","censor","disagree")}
    sum_= {x:m.sum(0) for x,m in matrices.items()}
    rc=len(records)
    rng=np.random.default_rng(seed)
    boot=rng.multinomial(rc,np.full(rc,1/rc),size=reps).astype(np.float64)
    def packed(m):
        return (boot @ m.reshape(rc,-1)).reshape(reps,*m.shape[1:])
    cb=packed(matrices["common"])
    stkeys=sorted({k for r in records for k in r["strata"]})
    st=np.stack([np.stack([r["strata"].get(k,np.zeros_like(r["common"])) for k in stkeys]) for r in records])
    sttot=st.sum(0)
    # Exact shared-support, fixed weighting by observed Tal-side decision mass.
    keep=np.minimum(sttot[:,0,0,0],sttot[:,1,0,0])>=20
    weights=sttot[keep,0,0,0].astype(float)
    std={}
    if len(weights):
        sb=packed(st[:,keep])
        sttot=sttot[keep]
        for j,d in enumerate(DEFS):
            v={}
            for motif,(f,g) in RATES.items():
                usable=np.minimum(sttot[:,0,j,g],sttot[:,1,j,g]) >= (5 if g==1 else 20)
                if not np.any(usable):
                    v[motif]={"strata":0}
                    continue
                q=weights[usable]; raw=sttot[usable,:,j,:]
                ratio=(raw[:,:,f]/raw[:,:,g]*q[:,None]).sum(0)/q.sum()
                bs=sb[:,usable][:,:,:,j,:]
                bt=(safe(bs[:,:,:,f],bs[:,:,:,g])*q[None,:,None]).sum(1)/q.sum()
                v[motif]={"strata":int(usable.sum()),"raw_support_by_role":raw[:,:,g].sum(0).tolist(),
                    "tal_rate":float(ratio[0]),"opponent_rate":float(ratio[1]),
                    "tal_minus_opponent":float(ratio[0]-ratio[1]),"ci95":ci(bt[:,0]-bt[:,1]),
                    "valid_bootstrap_draws":int(np.isfinite(bt[:,0]-bt[:,1]).sum())}
            std[d]=v
    out={}
    for j,d in enumerate(DEFS):
        arms={}
        for role,n in enumerate(("tal","opponent")):
            fixed=sum_["common"][role,j]; baseline=sum_["common"][role,0]
            rr={}
            for f,(i,k) in RATES.items():
                delta=safe(fixed[i],fixed[k])-safe(baseline[i],baseline[k])
                b=safe(cb[:,role,j,i],cb[:,role,j,k])-safe(cb[:,role,0,i],cb[:,role,0,k])
                rr[f]=dict(rate=float(fixed[i]/fixed[k]) if fixed[k] else None,
                           delta_vs_baseline=float(delta) if np.isfinite(delta) else None, ci95=ci(b))
            dc=sum_["disagree"][role,j]
            arms[n]={"common_horizon_counts":dview(fixed),"own_horizon_counts":dview(sum_["own"][role,j]),
                     "censor":cview(sum_["censor"][role,j]),"common_horizon_rates":rr,
                     "common_horizon_label_disagreements":{q:dict(added=int(a),lost=int(b))
                         for q,(a,b) in zip(DISAGREE_LABELS,dc,strict=True)}}
        pair={}
        for f,(i,k) in RATES.items():
            a,b=sum_["common"][:,j,:]
            v=safe(a[i],a[k])-safe(b[i],b[k])
            bs=safe(cb[:,0,j,i],cb[:,0,j,k])-safe(cb[:,1,j,i],cb[:,1,j,k])
            pair[f]={"delta":float(v) if np.isfinite(v) else None,"ci95":ci(bs)}
        out[d]={"definition":vars(DEFS[d]),"roles":arms,"common_horizon_role_contrast_unmatched":pair,
                "same_game_position_stratified_role_contrast":std.get(d,{})}
    return {"games":rc,"definitions":out,"pin_context_disagreements":dict(sum((Counter(r["pin_context_counts"]) for r in records),Counter()))}

def write(path,data):
    with path.open("x") as f:json.dump(data,f,indent=2,allow_nan=False);f.write("\n")

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--data",type=Path,required=True,help="Directory from the fixed phase5 corpora; only train/dev/screen are opened.")
    a.add_argument("--output",type=Path,required=True)
    a.add_argument("--reps",type=int,default=2000)
    a.add_argument("--seed",type=int,default=6783)
    o=a.parse_args()
    o.output.mkdir(parents=True,exist_ok=False)
    manifest=json.loads((o.data/"manifest.json").read_text())
    for i,n in enumerate(PARTS):
        p=o.data/(n+".pgn")
        source=digest(p)
        if source!=manifest["parts"][n]["pgn_sha256"]:
            raise ValueError(f"{n} hash mismatch")
        rec=[score(g,side_for(g,"Tal")) for g in read_games(p)]
        result=analyze(rec,o.reps,o.seed+i)
        result.update(source_sha256=source,reps=o.reps,seed=o.seed+i,
           notes=["Common support compares the same played positions with four replies observed; own support includes all observed windows for each definition.",
               "By-role intervals resample complete games preserving both actors; positional strata fix color/material/current ring pressure and early-vs-late middlegame.",
               "Logical censor bounds without assumptions about unplayed replies treat not-yet-tested future requirements as either failing or succeeding, without equating early win or loss with pressure.",
               "Geometric pin control discards only absolute pin legality checks and is not an engine-strength proxy. Same type is not same physical piece.",
               "Descriptive exploratory intervals, not a simultaneous significance claim or proof of tactical soundness/strategic intent."])
        write(o.output/(n+".json"),result)
        print(n,len(rec),result["definitions"]["baseline"]["roles"]["tal"]["own_horizon_counts"],flush=True)

if __name__=="__main__":
    main()
