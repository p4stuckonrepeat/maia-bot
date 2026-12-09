"""Offline learning targets from completed Tal trajectories.

Historical continuations are targets only. No engine evaluation, policy
changes, new checkpoints or per-position predictions are exported.
"""
from __future__ import annotations
import argparse,gzip,json
from collections import Counter
from pathlib import Path
import chess
from research.v6_independent import tactical_learning as learn
from research.v6_independent import foundation_loader as foundation
from research.v6_tactical_dataset.adjudicate import validate

TASKS=("initiative_4_8","initiative_12_16","quiet_build_4_8","defensive_relief_4_8","material_deficit_4_8")
def outcomes(row,b):
    # All trajectory deltas use the historical mover's perspective. No
    # future fields are used by the feature extractor.
    h=row["observed"]["horizons"]
    actual=next(x for x in row["alternatives"] if x["move"]==row["actual"])
    result={}
    if all(str(n) in h for n in (4,8)):
        p=[h[str(n)]["delta_king_pressure"] for n in (4,8)]
        result["initiative_4_8"]=int(min(p)>=2)
        if actual["quiet"] and actual["delta_pressure"]<2:
            result["quiet_build_4_8"]=int(min(p)>=2)
        # Defense opportunity is defined BEFORE the historical move.
        if learn.geom(b,b.turn)[3]>=.25:
            result["defensive_relief_4_8"]=int(max(h[str(n)]["delta_opponent_pressure"] for n in (4,8))<=-2)
        result["material_deficit_4_8"]=int(max(h[str(n)]["delta_material_cp"] for n in (4,8))<=-200)
    if all(str(n) in h for n in (4,8,12,16)):
        result["initiative_12_16"]=int(min(h[str(n)]["delta_king_pressure"] for n in (4,8,12,16))>=2)
    return result

def load_data(root):
    m=json.loads((root/"manifest.json").read_text())
    if m["role"]!="development" or m["distinct_released_boards"]!=701 or m["distinct_released_ids"]!=710:raise ValueError("unexpected data release")
    groups=learn.Groups(); records={};ids=set();boards=set();conflict=set()
    for category,info in m["categories"].items():
        count=0
        for name,sha in sorted(info["shard_sha256"].items()):
            p=root/name
            if Path(name).name!=name or learn.digest(p)!=sha:raise ValueError("shard hash")
            with gzip.open(p,"rt") as f:
                for line in f:
                    r=json.loads(line);_,b=validate(r);count+=1
                    meta=r["archival_development"]
                    if r["split"]!="development" or meta["known_v2_exposure"] not in ("v2_supervised_train","v2_development_exposed"):raise ValueError("protected historical role")
                    key=learn.fenkey(b);gid="game:"+r["game_id"]
                    groups.union(gid,"site:"+str(meta["site_year"]))
                    groups.union(gid,"board:"+key)
                    groups.union(gid,"prefix:"+" ".join(r["history"][:24]))
                    ids.add(r["id"]);boards.add(key)
                    move=chess.Move.from_uci(r["actual"]);child=b.copy(stack=True);child.push(move)
                    if child.is_game_over(claim_draw=False):continue
                    k=(r["game_id"],r["ply"])
                    targets=outcomes(r,b)
                    if k not in records:records[k]=dict(board=b,move=move,game=r["game_id"],group_key=gid,targets={},categories=set())
                    item=records[k]
                    if item["board"].fen()!=b.fen() or item["move"]!=move:raise ValueError("conflicting history")
                    item["categories"].add(category)
                    for t,v in targets.items():
                        if t in item["targets"] and item["targets"][t]!=v:conflict.add((k,t))
                        else:item["targets"][t]=v
        if count!=info["rows"]:raise ValueError("shard count")
    if len(boards)!=701 or len(ids)!=710:raise ValueError("release count")
    for k,t in conflict:records[k]["targets"].pop(t,None)
    rows=[]
    for r in records.values():
        if not r["targets"]:continue
        r["group"]=groups.root(r.pop("group_key"));rows.append(r)
    return rows,{"positions":len(rows),"groups":len({r["group"] for r in rows}),"conflicting_targets_removed":len(conflict),"source_boards":len(boards)}

def main():
    q=argparse.ArgumentParser(description=__doc__)
    for k in ("data","checkpoint","out"):q.add_argument("--"+k,type=Path,required=True)
    a=q.parse_args()
    rows,coverage=load_data(a.data)
    ref=foundation.load(a.checkpoint,"dsc-150m")
    cache={}
    for i,r in enumerate(rows):
        r["base"],r["hidden"]=learn.features(ref,"dsc-150m",r,cache)
        if (i+1)%100==0:print("historical features",i+1,len(rows),flush=True)
    report={"scope":"historical continuation auxiliary training only","source_commit":learn.SOURCE,
            "coverage":coverage,"tasks":{t:learn.compare(rows,t) for t in TASKS},
            "limitations":["Only played historical continuations; counterfactual plan success is unknown.",
                           "King-pressure geometry is an observable proxy, not a claim about Tal's intentions.",
                           "Material deficit is a descriptive target, not a reward or evidence of compensation.",
                           "Future horizons missing from a score are censored.",
                           "Development exposure and motif-enriched data preclude independent playing-strength claims.",
                           "No live decision policy, trained head, or individual moves exported."]}
    with a.out.open("x") as f:json.dump(report,f,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":main()
