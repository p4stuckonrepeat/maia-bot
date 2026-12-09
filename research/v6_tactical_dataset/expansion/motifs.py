"""Model-blind extraction of legal historical tactical motifs for development."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

import chess
import chess.pgn

from tal.protocol import game_id
from research.v6_independent.split_guard import identify, RESULTS, digest
from research.v6_independent.historical import pressure
from research.v6_independent.tactical import material, zwischenzug
from research.v6_tactical_dataset.extract import BOOK_SHA, MIN_PLY, fixture_at, position_key, describe

LABELS=("quiet_preparation_durable_4_8","defensive_resource_followthrough_4_8","zwischenzug_pattern")
BLOCK=re.compile(r"qualif|reserve|holdout|showcase|screen",re.I)

def token(*x):
    return hashlib.sha256("\0".join(str(a) for a in x).encode()).hexdigest()

def write(path,obj):
    with path.open("x",encoding="utf-8") as f:json.dump(obj,f,allow_nan=False,indent=2);f.write("\n")

def fixture_seed(quiet, mat_delta, initial_gain, gains, in_check, p0, relief, own):
    """Preserve old seeds; certify stricter follow-through only on observed paths."""
    g4,g8,g16=(gains.get(x) for x in (4,8,16))
    quieteligible=quiet and abs(mat_delta)<100 and initial_gain<2
    quietseed=quieteligible and ((g4 is not None and g4>=2) or (g8 is not None and g8>=3))
    quietstrict=quieteligible and g4 is not None and g8 is not None and g4>=2 and g8>=3
    quietlong=quietstrict and g16 is not None and g16>=2
    defendseed=in_check or (p0>=3 and relief>=2)
    if in_check:
        # Merely giving check a move ago does not qualify: the recorded board
        # must stay out of check after both later replies, without rising pressure.
        defensive_resolved=lambda x: not x[1] and x[0]<=p0
    else:
        defensive_resolved=lambda x: not x[1] and x[0]<=p0-2
    resolved=defendseed and 4 in own and 8 in own and all(defensive_resolved(own[n]) for n in (4,8))
    return dict(quiet_eligible=quieteligible,quiet_seed=quietseed,quiet_strict=quietstrict,
        quiet_long=quietlong,defend_seed=defendseed,defend_strict=resolved)

def signature(g, side):
    result=g.headers["Result"]
    return "draw" if result=="1/2-1/2" else "win" if (result=="1-0")==side else "loss"

def after_moves(g):
    b=g.board();moves=list(g.mainline_moves())
    if not moves or b.fen()!=chess.STARTING_FEN or g.errors or g.headers["Result"] not in RESULTS:
        raise ValueError("fixed standard legal completed Tal history required")
    boards=[]
    for m in moves:
        if m not in b.legal_moves:raise ValueError("illegal historic move")
        boards.append(b.copy(stack=False)); b.push(m)
    boards.append(b.copy(stack=False))
    end=b.outcome(claim_draw=False)
    if end and end.result()!=g.headers["Result"]:raise ValueError("result disagrees with board")
    return moves,boards

def pending_recapture(b,variation):
    if not zwischenzug(b,variation[0],variation):return None
    prior=b.copy(stack=True);previous=prior.pop(); target=previous.to_square
    immediate=[m.uci() for m in b.generate_legal_captures() if m.to_square==target]
    order=[]
    b=b.copy(stack=False)
    for i,m in enumerate(variation[:5]):
        order.append(m.uci())
        if i%2==0 and i>0 and b.is_capture(m) and m.to_square==target:
            return dict(original_capture=previous.uci(),deferred_square=chess.square_name(target),
                 immediately_available_recaptures=immediate,intermediate_sequence=order,recapture_ply=i+1)
        b.push(m)
    raise AssertionError("existing pattern but no verified deferred capture")

def add(counters,kind,outcome,n=1):
    counters["all"][kind]+=n
    counters[outcome][kind]+=n

def scan(g,item,book):
    actor=identify(g)
    if actor is None or game_id(actor)!=item["id"]:raise ValueError("manifest game identity mismatch")
    side=actor["tal"]
    moves,bs=after_moves(g);b=chess.Board()
    blocked={int(i) for i in item.get("blocked_plies",[])}
    if any(not 0<=i<=len(moves) for i in blocked):raise ValueError("out-of-range blocked ply")
    result=signature(g,side)
    counts=defaultdict(Counter)
    cache={}
    def snapshot(i):
        if i in blocked:raise ValueError("refusing protected feature snapshot")
        if i not in cache:
            bb=bs[i]
            cache[i]=(pressure(bb,side),pressure(bb,not side),material(bb,side),bb.is_check())
        return cache[i]
    out=[]
    for i,move in enumerate(moves):
        if b.turn==side and i>=MIN_PLY:
            add(counts,"focal_turns_after_min_ply",result)
            if i in blocked:
                add(counts,"protected_board_skips",result)
            # Do not selectively remove a protected intermediate position then
            # compute an apparently continuous tactical trajectory.
            elif any(x in blocked for x in range(i+1,min(i+16,len(moves))+1)):
                add(counts,"protected_future_window_skips",result)
            elif b.legal_moves.count()<3:
                add(counts,"forced_or_fewer_than_three_legal",result)
            elif any(v>0 and chess.Move.from_uci(u) in b.legal_moves for u,v in
                     book["white" if side else "black"].get(position_key(b),{}).items()):
                add(counts,"known_book_skips",result)
            else:
                add(counts,"eligible_decisions",result)
                p0,q0,m0,check=snapshot(i)
                p1,q1,m1,_=snapshot(i+1)
                quiet=not (b.gives_check(move) or b.is_capture(move) or move.promotion)
                gains={};own={}
                for n in (4,8,16):
                    if i+n<=len(moves):
                        z=snapshot(i+n)
                        gains[n]=z[0]-p0;own[n]=(z[1],z[3])
                q=fixture_seed(quiet,m1-m0,p1-p0,gains,check,q0,q0-q1,own)
                w={}
                if q["quiet_eligible"]:
                    add(counts,"quiet_delay_opportunities",result)
                    if 8 not in gains:add(counts,"quiet_delay_censored_before_8",result)
                    elif not q["quiet_strict"]:add(counts,"quiet_durability_failed_4_8",result)
                if q["quiet_seed"]:add(counts,"quiet_seed_legacy",result)
                if q["quiet_strict"]:
                    add(counts,LABELS[0],result)
                    if q["quiet_long"]:add(counts,"quiet_preparation_persistent_16",result)
                    elif 16 in gains:add(counts,"quiet_persistence_at_16_failed",result)
                    else:add(counts,"quiet_censored_before_16",result)
                    w[LABELS[0]]=dict(quiet_delayed=True,attacking_pressure_gain_by_ply=gains,
                                      survives_ply16=(q["quiet_long"] if 16 in gains else None))
                if q["defend_seed"]:
                    add(counts,"defensive_resource_seed_legacy",result)
                    add(counts,"defense_in_check_seed" if check else "defense_pressure_relief_seed",result)
                    if 8 not in gains:add(counts,"defense_followthrough_censored_before_8",result)
                    elif not q["defend_strict"]:add(counts,"defense_followthrough_failed_4_8",result)
                    else:
                        active=gains[4]>=2 and gains[8]>=2
                        add(counts,LABELS[1],result)
                        if active:add(counts,"defensive_active_counterpressure_4_8",result)
                        w[LABELS[1]]=dict(initially_in_check=check,initial_opponent_pressure=q0,
                           immediate_opponent_pressure_delta=q1-q0,
                           followthrough_by_ply={n:{"opponent_pressure":v[0],"in_check":v[1]} for n,v in own.items()},
                           active_counterpressure_4_8=active)
                if i and (b.gives_check(move) or b.is_capture(move)):
                    pre=bs[i-1];prev=moves[i-1]
                    if pre.is_capture(prev) and not pre.is_en_passant(prev) and move.to_square!=prev.to_square:
                        add(counts,"intermediate_forcing_seed_opportunities",result)
                        z=pending_recapture(b,moves[i:i+5])
                        if z:
                            add(counts,LABELS[2],result)
                            if z["immediately_available_recaptures"]:add(counts,"zwischenzug_immediate_recapture_legal",result)
                            w[LABELS[2]]=z
                        elif i+5>len(moves):add(counts,"zwischenzug_window_censored_without_capture",result)
                        else:add(counts,"zwischenzug_window_observed_no_return",result)
                if w:
                    out.append(dict(id=token("v6-expansion",item["id"],i)[:24],game_id=item["id"],
                        ply=i,evidence=w,side=side,outcome=result,origin=item.get("origin","unknown"),
                        year=g.headers["Date"][:4],source_result=g.headers["Result"],
                        book_free=True,history=[m.uci() for m in b.move_stack],remaining_plies=len(moves)-i))
        b.push(move)
    return out,counts

def quota(rows,cap,seed):
    """Prefer one independent game per motif, balanced nonempty source/result/color buckets."""
    selections={}
    for name in LABELS:
        pools=defaultdict(list)
        for r in rows:
            if name in r["evidence"]:
                pools[(r["origin"],r["outcome"],r["side"])].append(r)
        for k in pools:pools[k].sort(key=lambda r:token(seed,name,r["game_id"],r["ply"]))
        seen=set();picked=[]
        keys=sorted(pools,key=str)
        while keys and len(picked)<cap:
            for k in list(keys):
                while pools[k] and pools[k][-1]["game_id"] in seen:pools[k].pop()
                if not pools[k]:keys.remove(k);continue
                r=pools[k].pop();seen.add(r["game_id"]);picked.append(r)
                if len(picked)==cap:break
        selections[name]=picked
    return selections

def project(r,game):
    b=game.board();moves=list(game.mainline_moves())
    for m in moves[:r["ply"]]:b.push(m)
    case=fixture_at(r["game_id"],"development",b,moves[r["ply"]:])
    if not case:raise ValueError("positive motif lacks a legal comparator case")
    p0=case["motifs"]["actor_pressure"]
    q0=case["motifs"]["opponent_pressure"]
    m0=case["motifs"]["material_balance_cp"]
    def append(choice,kind):
        # Same legal UCI appears once even if it also fit a more generic control.
        case["alternatives"]=[a for a in case["alternatives"] if a["move"]!=choice["move"]]
        case["alternatives"].append(dict(choice,kind=kind))
    if z:=r["evidence"].get(LABELS[2]):
        choices=[describe(b,chess.Move.from_uci(u),b.turn,p0,m0,q0)
                 for u in z["immediately_available_recaptures"]]
        if choices:
            append(min(choices,key=lambda a:(a["cheap_loss_cp"],a["move"])),"immediate_recapture")
    if LABELS[1] in r["evidence"]:
        choices=[describe(b,m,b.turn,p0,m0,q0) for m in b.legal_moves if m!=moves[r["ply"]]]
        plausible=[a for a in choices if a["defense_relief"]<=0 and a["cheap_loss_cp"]<175]
        if plausible:
            preferred=min(plausible,key=lambda a:(a["cheap_loss_cp"],-a["defense_relief"],a["move"]))
            if not any(x["kind"]=="immediate_recapture" and x["move"]==preferred["move"]
                       for x in case["alternatives"]):
                append(preferred,"legal_nonrelieving_defense_control")
    priority={"historical":0,"immediate_recapture":1,"legal_nonrelieving_defense_control":2}
    case["alternatives"]=sorted(case["alternatives"],key=lambda x:priority.get(x["kind"],3))[:4]
    case.update(id=r["id"],motif_evidence=r["evidence"],split="development",
                tags=list(dict.fromkeys([*case["tags"],*r["evidence"]])),
                metadata={"year":r["year"],"source_outcome":r["outcome"],"source_score_result":r["source_result"],
                          "origin":r["origin"],"book_free":r["book_free"]},
                human_annotation_status="unreviewed_machine_geometry")
    return case

def main():
    q=argparse.ArgumentParser(description=__doc__)
    q.add_argument("--data",type=Path,required=True)
    q.add_argument("--output",type=Path,required=True)
    q.add_argument("--book",type=Path,default=Path("book-tal.json"))
    q.add_argument("--quota",type=int,default=100)
    q.add_argument("--seed",default="tal-v6-development-motif-expansion-1")
    a=q.parse_args()
    if a.quota<1 or any(BLOCK.search(x) for x in a.data.parts):q.error("development only and positive quota required")
    manifest=json.loads((a.data/"manifest.json").read_text())
    part=manifest["parts"]["development"]
    path=a.data/"development.pgn"
    if digest(path)!=part["sha256"]:raise ValueError("development source hash mismatch")
    membership=json.loads((a.data/"development-membership.json").read_text())
    items={x["id"]:x for x in membership["development"]}
    if len(items)!=part["games"]:raise ValueError("game membership count differs")
    if digest(a.book)!=BOOK_SHA:raise ValueError("known original Tal book SHA mismatch")
    book=json.loads(a.book.read_text())
    source_games={}; rows=[];counts=defaultdict(Counter);source_counts=defaultdict(Counter)
    with path.open(encoding="utf-8-sig") as f:
        while g:=chess.pgn.read_game(f):
            r=identify(g)
            gid=game_id(r)
            if gid in source_games or gid not in items:raise ValueError("duplicated or unauthorized game")
            source_games[gid]=g
            x,d=scan(g,items[gid],book)
            for k,v in d.items():counts[k].update(v)
            source_counts[items[gid].get("origin","unknown")].update(d["all"])
            rows.extend(x)
    if source_games.keys()!=items.keys():raise ValueError("incomplete authorized cohort")
    picks=quota(rows,a.quota,a.seed)
    chosen={r["id"]:r for v in picks.values() for r in v}
    owners={r["id"]:[n for n,rs in picks.items() if any(q["id"]==r["id"] for q in rs)] for r in chosen.values()}
    a.output.mkdir(parents=True,exist_ok=False)
    with (a.output/"motifs-development.jsonl").open("x",encoding="utf-8") as f:
        for i,r in sorted(chosen.items()):
            x=project(r,source_games[r["game_id"]]);x["selection_labels"]=owners[i]
            f.write(json.dumps(x,ensure_ascii=False,allow_nan=False)+"\n")
    report={"scope":"development only; no human expert ratings, model outcomes, or reserve data",
       "games":len(source_games),"source_pgn_sha256":digest(path),"membership_sha256":digest(a.data/"development-membership.json"),
       "quota_per_motif":a.quota,"selection_seed":a.seed,"selected_unique_positions":len(chosen),
       "scan_counts":{k:dict(v) for k,v in counts.items()},"scan_counts_by_source":{k:dict(v) for k,v in source_counts.items()},"labels":{}}
    for motif in LABELS:
        rr=[r for r in rows if motif in r["evidence"]];sel=picks[motif]
        report["labels"][motif]={"observed_positives":len(rr),"observed_unique_games":len({r["game_id"] for r in rr}),
            "selected":len(sel),"selected_unique_games":len({r["game_id"] for r in sel}),
            "observed_outcomes":dict(Counter(r["outcome"] for r in rr)),"selected_outcomes":dict(Counter(r["outcome"] for r in sel)),
            "selected_by_origin":dict(Counter(r["origin"] for r in sel)),
            "selected_persistent_ply16":sum(r["evidence"][motif].get("survives_ply16") is True for r in sel) if motif==LABELS[0] else None,
            "selected_defensive_counterpressure":sum(r["evidence"][motif].get("active_counterpressure_4_8") is True for r in sel) if motif==LABELS[1] else None,
            "selected_immediate_legal_return":sum(bool(r["evidence"][motif].get("immediately_available_recaptures")) for r in sel) if motif==LABELS[2] else None}
    report["cases_sha256"]=digest(a.output/"motifs-development.jsonl")
    write(a.output/"motifs-summary.json",report)
    print(json.dumps(report["labels"],indent=2),flush=True)

if __name__=="__main__":
    main()
