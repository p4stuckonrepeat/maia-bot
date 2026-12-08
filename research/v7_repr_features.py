"""Dense causal trajectory features and masked future targets from legal PGNs only."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import chess
import numpy as np

from research.unseen_benchmark import phase
from research.v7_attack_motifs import zone_units, mat, carry_ids

PARTS=("train","dev","screen")
HORIZONS=(1,2,4)
STEPS=8
SLOTS=tuple(sorted(chess.Board().piece_map()))
SLOT_DIM=6
GLOBAL_NAMES=("pressure_for","pressure_against","units_for","units_against",
    "material","passed_for","passed_against","isolated_for","isolated_against",
    "doubled_for","doubled_against","chain_for","chain_against","blocked_pawns",
    "king_cover_for","king_cover_against","open_king_files_for","open_king_files_against",
    "king_escape_for","king_escape_against","mobility","check","nonpawns","ply")
TARGET_NAMES=("pressure_change","counterpressure_change","retained_attacking_pieces",
    "attacking_unit_change","passed_pawn_change","opponent_passed_pawn_change",
    "pawn_weakness_change","king_cover_change","opponent_king_cover_change",
    "initiative_over_window","material_change","pressure_with_sustained_deficit")
CONF_NAMES=("era","era_known","actor_elo","actor_elo_known","opponent_elo","opponent_elo_known",
    "actor_white","ply","middle","end","material","pressure","counterpressure","mobility",
    "open_e4","open_d4","open_c4","open_nf3","reply_e5","reply_c5","reply_d5","reply_nf6")

def rel_square(sq,side):
    return sq if side else chess.square_mirror(sq)

def pawn_measures(b,c):
    pawns=b.pieces(chess.PAWN,c); opp=b.pieces(chess.PAWN,not c)
    files=[len(pawns&chess.SquareSet(f)) for f in chess.BB_FILES]
    byfile={j:[chess.square_rank(s) for s in opp&chess.SquareSet(f)] for j,f in enumerate(chess.BB_FILES)}
    delta=1 if c else -1
    passed=sum(not any(delta*(r-chess.square_rank(s))>0
                    for j in range(max(0,chess.square_file(s)-1),min(8,chess.square_file(s)+2))
                    for r in byfile[j]) for s in pawns)
    isolated=sum(n for i,n in enumerate(files) if not ((i>0 and files[i-1]) or (i<7 and files[i+1])))
    doubles=sum(max(0,f-1) for f in files)
    linked=sum(bool(b.attackers_mask(c,s)&int(pawns)) for s in pawns)
    blocked=sum(0<=s+8*delta<64 and s+8*delta in opp for s in pawns)
    k=b.king(c)
    if k is None: return passed,isolated,doubles,linked,blocked,0,0,0
    kf=chess.square_file(k); kr=chess.square_rank(k)
    cover=sum(1<=delta*(chess.square_rank(s)-kr)<=2 and abs(chess.square_file(s)-kf)<=1 for s in pawns)
    opens=sum(files[i]==0 for i in range(max(0,kf-1),min(8,kf+2)))
    safe=sum(not b.attackers_mask(not c,s) for s in chess.scan_forward(chess.BB_KING_ATTACKS[k]&~b.occupied_co[c]))
    return passed,isolated,doubles,linked,blocked,cover,opens,safe

def frame(b,c,ids,last,ply):
    p,att=zone_units(b,c,ids);q,opp=zone_units(b,not c,ids)
    a=pawn_measures(b,c); o=pawn_measures(b,not c)
    vec=np.asarray([p,q,len(att)/8,len(opp)/8,mat(b,c)/16,
        a[0]/8,o[0]/8,a[1]/8,o[1]/8,a[2]/8,o[2]/8,a[3]/8,o[3]/8,(a[4]+o[4])/8,
        a[5]/6,o[5]/6,a[6]/3,o[6]/3,a[7]/8,o[7]/8,
        b.legal_moves.count()/48,float(b.is_check()),(b.occupied&~(b.pawns|b.kings)).bit_count()/14,
        min(1.5,ply/120)],dtype=np.float32)
    lookup={rel_square(orig,c):sq for sq,orig in ids.items()}
    blocks=[]
    for slot in SLOTS:
        if slot not in lookup:
            blocks.append([0.]*SLOT_DIM)
            continue
        sq=lookup[slot]
        o_sq=rel_square(sq,c)
        orig=ids[sq]
        blocks.append([1.,chess.square_file(o_sq)/7,chess.square_rank(o_sq)/7,
            min(1.,(ply-last.get(orig,0))/20),float(orig in att or orig in opp),
            b.piece_type_at(sq)/6])
    return vec,np.concatenate((vec,np.asarray(blocks,dtype=np.float32).reshape(-1))),att

def value(obj,k):
    try:v=float(obj.get(k) or 0)
    except (TypeError,ValueError):v=0.
    return v, float(v>0)

def parse_color(obj):
    s=obj["color"]
    if isinstance(s,bool):return s
    if isinstance(s,str) and s.casefold() in ("white","black","w","b","true","false"):
        return s.casefold() in ("white","w","true")
    raise ValueError(f"unrecognizable actor color {s!r}")

def context(obj,bphase,side,g,us):
    me,has=value(obj,"mover_elo");them,oth=value(obj,"opponent_elo");year,y=value(obj,"year")
    w=us[0][:2];z=us[1][:2] if len(us)>1 else ""
    return np.asarray([(year-1970)/15 if y else 0,y,(me-2500)/350 if has else 0,has,
        (them-2500)/350 if oth else 0,oth,float(side),g[23],
        float(bphase=="middlegame"),float(bphase=="endgame"),g[4],g[0],g[1],g[20],
        *[float(w==x) for x in ("e4","d4","c4","f3")],*[float(z==x) for x in ("e5","c5","d5","f6")]],dtype=np.float32)

def targets(here,forward,h):
    # Observed positional consequences, not judgments of intended sacrifice.
    mark=np.zeros(len(TARGET_NAMES),dtype=bool)
    vec=np.zeros(len(TARGET_NAMES),dtype=np.float32)
    if len(forward)<h:return vec,mark
    a,_,active=here; b=forward[h-1][0]
    retain=set(active)
    for row in forward[:h]:retain.intersection_update(row[2])
    init=float(np.mean([row[0][0]-row[0][1] for row in forward[:h]])-(a[0]-a[1]))
    deficit=all(row[0][4]<=-.125 for row in forward[:h])
    vec[:]=[b[0]-a[0],b[1]-a[1],len(retain)/8,b[2]-a[2],b[5]-a[5],b[6]-a[6],
        (b[7]+b[9])-(a[7]+a[9]),b[14]-a[14],b[15]-a[15],init,b[4]-a[4],b[0]-a[0] if deficit else 0]
    mark[:]=True
    mark[2]=bool(active)
    mark[11]=deficit
    return vec,mark

def game(obj,anchors):
    side=parse_color(obj)
    moves=obj["moves"]
    stable=hashlib.sha256(" ".join(moves).encode()).hexdigest()
    if obj["game_id"]!=stable:raise ValueError("unexpected game hash")
    if obj["result"] not in ("1-0","0-1","1/2-1/2"):raise ValueError("incomplete game")
    b=chess.Board()
    ids={sq:sq for sq in b.piece_map()}; last={sq:0 for sq in ids}
    own=[];meta=[]
    for ply,u in enumerate(moves):
        if b.turn==side:
            own.append(frame(b,side,ids,last,ply))
            meta.append((ply,phase(b)," ".join(b.fen().split()[:4]),b.is_check()))
        m=chess.Move.from_uci(u)
        if m not in b.legal_moves:raise ValueError("illegal game score")
        last[ids[m.from_square]]=ply+1
        if b.is_castling(m):
            rok=chess.square(7 if b.is_kingside_castling(m) else 0,chess.square_rank(m.from_square))
            last[ids[rok]]=ply+1
        carry_ids(b,m,ids);b.push(m)
    result=b.outcome(claim_draw=False)
    if result and result.result()!=obj["result"]:raise ValueError("game result mismatch")
    allowed=[i for i,(_,p,_,check) in enumerate(meta) if p=="middlegame" and not check]
    if len(allowed)>anchors:
        # Evenly spaced actor turns independent of labels. Do not select only long futures.
        slot=np.linspace(0,len(allowed)-1,anchors,dtype=int)
        allowed=[allowed[j] for j in slot]
    rows=[]
    for i in allowed:
        ply,p,fen,_=meta[i]; current=own[i]
        past=own[max(0,i+1-STEPS):i+1]
        h=np.zeros((STEPS,len(current[1])),dtype=np.float32)
        hg=np.zeros((STEPS,len(current[0])),dtype=np.float32)
        h[-len(past):]=np.stack([r[1] for r in past]);hg[-len(past):]=np.stack([r[0] for r in past])
        hm=np.arange(STEPS)>=STEPS-len(past)
        future=own[i+1:i+1+max(HORIZONS)]
        labels=[targets(current,future,j) for j in HORIZONS]
        evt=obj["event_key"]
        event=json.dumps(evt,sort_keys=True,separators=(",",":"),ensure_ascii=True) if not isinstance(evt,str) else evt
        me,has=value(obj,"mover_elo");them,oth=value(obj,"opponent_elo")
        year,_=value(obj,"year")
        stratum=f"{int(year)//5}|{p}|{int(side)}|{int(has)}{int(oth)}"
        rows.append(dict(history=h,history_global=hg,history_mask=hm,stratum=stratum,
            target=np.stack([r[0] for r in labels]),target_mask=np.stack([r[1] for r in labels]),
            confound=context(obj,p,side,current[0],moves),game=stable,player=obj["player"],
            event=event,phase=p,ply=ply,side=side,fen=fen))
    return rows

def filehash(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("--data",type=Path,required=True)
    q.add_argument("--output",type=Path,required=True)
    q.add_argument("--anchors-train",type=int,default=10)
    q.add_argument("--anchors-other",type=int,default=8)
    a=q.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    seen=set(); gseen=set(); eseen=set();rep={}
    for part in PARTS:
        path=a.data/(part+".jsonl")
        anchors=a.anchors_train if part=="train" else a.anchors_other
        rows=[]; pre=0; gs=set();es=set();roles=Counter()
        for line in path.read_text().splitlines():
            obj=json.loads(line)
            g=obj["game_id"]
            if g in gs:raise ValueError("duplicate serialized physical game")
            gs.add(g)
            e=json.dumps(obj["event_key"],sort_keys=True)
            es.add(e)
            r=game(obj,anchors);pre+=len(r)
            keep=[v for v in r if v["fen"] not in seen]
            if keep: roles[obj["player"]]+=1
            rows.extend(keep)
        if gs&gseen or es&eseen:raise ValueError("game/event collision across partitions")
        gseen|=gs; eseen|=es;seen.update(r["fen"] for r in rows)
        if not rows:raise ValueError("empty representation partition")
        fields={k:np.asarray([r[k] for r in rows]) for k in rows[0]}
        np.savez_compressed(a.output/(part+".npz"),**fields)
        masks=fields["target_mask"]
        rep[part]={"source_sha256":filehash(path),"feature_sha256":filehash(a.output/(part+".npz")),
          "source_games":len(gs),"event_groups":len(es),"rows":len(rows),"rows_before_fen_filter":pre,
          "retained_games_by_player":dict(roles),"rows_by_player":dict(Counter(fields["player"].tolist())),
          "observed_targets":masks.sum(0).tolist(),"anchor_limit":anchors}
        print(part,rep[part],flush=True)
    (a.output/"manifest.json").write_text(json.dumps(
        {"splits":rep,"horizons":HORIZONS,"history_actor_turns":STEPS,"global_names":GLOBAL_NAMES,
         "target_names":TARGET_NAMES,"confound_names":CONF_NAMES,"slot_dim":SLOT_DIM,
         "censoring":"At-risk anchors selected without looking at future support; missing future, no starting attacker and no sustained deficit explicitly masked.",
         "scope":"No reserve, annotations, outcome class, player name, event name or PGN metadata enter history; explicit controls only separately."},indent=2)+"\n")
if __name__=="__main__":main()
