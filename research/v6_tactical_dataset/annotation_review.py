"""Blind offline chess review packets and game-clustered dual-review agreement."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import hmac
import json
from pathlib import Path
import random
import re

import chess

SCHEMA="tal-v6-dual-human-review-v1"
ROLES={"train","fit","dev","development","public"}
BLOCK=re.compile(r"reserve|qualif|holdout|hidden|test|screen",re.I)
VALUES={"yes","no","unclear","not_applicable"}
LABELS={
    "historical":("quiet_preparation","initiative_transfer","defensive_counterplay",
        "zwischenzug","sustained_pressure","material_concession"),
    "hypothetical":("credible_defensive_reply","plausible_compensation",
        "unsupported_material_risk","appropriate_restraint","zwischenzug_candidate"),
}
TEMPLATE=("item_id","label","value","evidence","notes")

def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def write(path,obj):
    with path.open("x",encoding="utf-8") as f:
        json.dump(obj,f,ensure_ascii=False,allow_nan=False,indent=2)
        f.write("\n")

def token(seed,*bits):
    payload=json.dumps(bits,ensure_ascii=False,separators=(",",":")).encode()
    return hmac.new(seed.encode(),payload,"sha256").hexdigest()[:26]

def uci(x):
    return x.get("move",x.get("uci")) if isinstance(x,dict) else x

def push_line(board,moves):
    if not isinstance(moves,list):
        raise ValueError("expected an explicit list of UCI plies")
    result=[]
    for move in moves:
        u=uci(move)
        if not isinstance(u,str):raise ValueError("expected legal UCI")
        m=board.parse_uci(u)
        if m not in board.legal_moves:raise ValueError("illegal/invalid UCI")
        result.append(m.uci())
        board.push(m)
    return result

def prefix(row):
    initial=row.get("initial_fen",chess.STARTING_FEN)
    if initial!=chess.STARTING_FEN:
        raise ValueError("annotation fixtures require a normal chess starting board")
    h=row.get("history")
    fen=chess.Board(row["fen"])
    if not fen.is_valid():raise ValueError("invalid review FEN")
    b=chess.Board()
    moves=push_line(b,h)
    if b.fen()!=fen.fen() or len(moves)!=row["ply"]:
        raise ValueError("PGN prefix, ply, and decision FEN do not replay identically")
    side=row.get("side")
    if side is not None and side not in (b.turn,"white" if b.turn else "black","w" if b.turn else "b"):
        raise ValueError("review side differs from FEN")
    return b,moves

def played(row,b):
    actual=uci(row["actual"])
    forward=row.get("observed",{})
    if isinstance(forward,dict):
        forward=next((forward[k] for k in ("historical_uci","uci_line","continuation","moves","future_moves")
                      if isinstance(forward.get(k),list)),[])
    if not isinstance(forward,list):
        forward=[]
    seq=forward[:8]
    if not seq or uci(seq[0])!=actual:seq=[actual,*seq[:7]]
    return push_line(b.copy(stack=True),seq)

def build(path,seed,roles,limit=0):
    if not roles or not roles<=ROLES or any(BLOCK.search(x) for x in path.parts):
        raise ValueError("choose a dedicated authorized fit/dev/public input outside protected paths")
    manifest={}
    packet={}
    seen=set()
    selected=0
    with path.open(encoding="utf-8") as f:
        for i,line in enumerate(f,1):
            if not line.strip():continue
            r=json.loads(line)
            role=r.get("split")
            if role not in ROLES:raise ValueError(f"line {i}: refuses non-reviewable split")
            if role not in roles:continue
            if limit and selected>=limit:continue
            raw=r["id"]
            cluster=r["game_id"]
            if not isinstance(raw,str) or not raw or raw in seen or not isinstance(cluster,str) or not cluster:
                raise ValueError("need unique source IDs and nonempty game cluster IDs")
            seen.add(raw)
            b,h=prefix(r)
            actual=played(r,b)
            context={"fen":b.fen(),"history":h,"actor":"white" if b.turn else "black","ply":r["ply"]}
            def item(mode,move=None):
                key=token(seed,"item",raw,mode,move)
                meta=dict(mode=mode,source_id=raw,game_id=cluster,split=role,move=move)
                base=dict(item_id=key,mode=mode,**context)
                # Whitelist only; never export source ids, tags, engines, player names, or scores.
                if mode=="historical":base["played_continuation"]=actual
                else:base["candidate_uci"]=move
                manifest[key]=meta
                packet[key]=base
            item("historical")
            choices={actual[0]}
            for a in r.get("alternatives",[]):
                move=push_line(b.copy(stack=True),[a])[0]
                choices.add(move)
            for move in sorted(choices):
                item("hypothetical",move)
            selected+=1
    if not packet:raise ValueError("no authorized positions selected")
    return manifest,packet,selected

def export(a):
    if len(a.seed)<12 or len(set(a.reviewers))!=2:
        raise ValueError("two unique reviewer aliases and a seed of >=12 characters required")
    if any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,32}",r) for r in a.reviewers):
        raise ValueError("use short filesystem-safe reviewer aliases")
    manifest,packet,n=build(a.input,a.seed,set(a.role),a.limit)
    a.output.mkdir(parents=True,exist_ok=False)
    private=(a.output/"coordinator-only")
    private.mkdir(mode=0o700)
    write(private/"assignment.json",dict(schema=SCHEMA,fixture_sha256=sha(a.input),selected_cases=n,
        allowed_review_roles=sorted(set(a.role)),items=manifest))
    for reviewer in a.reviewers:
        directory=a.output/("reviewer-"+reviewer)
        directory.mkdir(mode=0o700)
        for mode,labels in LABELS.items():
            items=sorted([p for p in packet.values() if p["mode"]==mode],
                         key=lambda item:token(a.seed,"order",reviewer,item["item_id"]))
            stage=directory/("stage-1-hypothetical" if mode=="hypothetical" else "stage-2-historical")
            stage.mkdir(mode=0o700)
            write(stage/(mode+"-cases.json"),dict(schema=SCHEMA,reviewer=reviewer,mode=mode,
                  instructions="Read annotation.md. Complete hypothetical before opening historical cases.",
                  fields=LABELS[mode],items=items))
            with (stage/(mode+"-template.csv")).open("x",newline="",encoding="utf-8") as f:
                w=csv.writer(f);w.writerow(TEMPLATE)
                for item in items:
                    for label in labels:w.writerow((item["item_id"],label,"","",""))
    print(json.dumps({"selected_positions":n,"blind_items":len(packet),"reviewer_packets":len(a.reviewers)}))

def get_reviews(paths,assignment):
    by={}
    for path in paths:
        if path.suffix==".csv":
            with path.open(newline="",encoding="utf-8-sig") as f:
                rd=csv.DictReader(f)
                if tuple(rd.fieldnames or ())!=TEMPLATE:raise ValueError("CSV schema must match template")
                rows=list(rd)
        elif path.suffix==".json":
            with path.open(encoding="utf-8") as f:
                data=json.load(f)
            if data.get("schema")!=SCHEMA:raise ValueError("JSON reviews require matching schema")
            rows=data.get("reviews",[])
        else:
            raise ValueError("use CSV or review JSON")
        for r in rows:
            key=(r.get("item_id"),r.get("label"))
            item=assignment.get(key[0])
            if not item or key[1] not in LABELS[item["mode"]]:raise ValueError("unknown item or label")
            if key in by:raise ValueError("duplicate item/label")
            v=r.get("value","")
            if not isinstance(v,str) or (v not in VALUES and v!=""):
                raise ValueError("value must be yes/no/unclear/not_applicable or blank")
            if v in ("yes","no") and not str(r.get("evidence","")).strip():
                raise ValueError("definite judgments require a board/line justification")
            by[key]=v or "missing"
    return by

def metrics(a,b,c,d):
    n=a+b+c+d
    def pct(x,y):return x/y if y else None
    acc=pct(a+d,n)
    exp=((a+b)*(a+c)+(c+d)*(b+d))/(n*n) if n else None
    return dict(binary_pairs=n,yes_yes=a,yes_no=b,no_yes=c,no_no=d,
        observed_agreement=acc,positive_agreement=pct(2*a,2*a+b+c),negative_agreement=pct(2*d,2*d+b+c),
        expected_chance_agreement=exp,cohen_kappa=(acc-exp)/(1-exp) if n and exp<1 else None)

def quantile(values,p):
    x=sorted(values);l=(len(x)-1)*p;i=int(l)
    return x[i]*(1-(l-i))+x[min(i+1,len(x)-1)]*(l-i)

def tabulate(assignment,left,right,reps=2000,seed=8861):
    output={}
    for mode,labels in LABELS.items():
        subset={k:v for k,v in assignment.items() if v["mode"]==mode}
        output[mode]={}
        for label in labels:
            pairs=Counter()
            clusters=defaultdict(lambda:[0,0,0,0])
            disagreement=[]
            for item,m in subset.items():
                a=left.get((item,label),"missing");b=right.get((item,label),"missing")
                pairs[a,b]+=1
                if a in ("yes","no") and b in ("yes","no"):
                    index=2*int(a=="no")+int(b=="no")
                    clusters[m["game_id"]][index]+=1
                    if a!=b:disagreement.append({"item_id":item,"left":a,"right":b})
            pair_count=sum(pairs.values()); mat=[sum(x[i] for x in clusters.values()) for i in range(4)]
            point=metrics(*mat); rng=random.Random(seed)
            boots=defaultdict(list)
            q=[clusters[k] for k in sorted(clusters)]
            if len(q)>=5 and point["binary_pairs"]>=10:
                for _ in range(reps):
                    x=rng.choices(q,k=len(q))
                    d=metrics(*(sum(k) for k in zip(*x)))
                    for s in ("cohen_kappa","observed_agreement","positive_agreement","negative_agreement"):
                        if d[s] is not None:boots[s].append(d[s])
            both_present=sum(n for (a,b),n in pairs.items() if "missing" not in (a,b))
            results={**point,"assigned_items":pair_count,"both_submitted":both_present,
                "binary_coverage":point["binary_pairs"]/pair_count if pair_count else None,
                "independent_games_with_binary_pair":len(q),"binary_conflicts":disagreement,
                "all_value_pair_counts":{f"{a}|{b}":n for (a,b),n in sorted(pairs.items())},
                "per_reviewer_value_counts":{
                    prefix:{v:sum(n for pair,n in pairs.items() if pair[axis]==v)
                            for v in ("yes","no","unclear","not_applicable","missing")}
                    for axis,prefix in enumerate(("left","right"))},
                "bootstrap_ci95":{s:[quantile(boots[s],.025),quantile(boots[s],.975)]
                     if len(boots[s])>=max(100,.65*reps) else None
                     for s in ("cohen_kappa","observed_agreement","positive_agreement","negative_agreement")},
                "valid_bootstrap_draws":{s:len(boots[s]) for s in ("cohen_kappa","observed_agreement",
                                                                  "positive_agreement","negative_agreement")}}
            output[mode][label]=results
    return output

def agree(a):
    x=json.loads(a.assignment.read_text(encoding="utf-8"))
    assignment=x.get("items")
    if x.get("schema")!=SCHEMA or not assignment or any(i["split"] not in ROLES for i in assignment.values()):
        raise ValueError("invalid or unauthorized assignment map")
    if a.left_alias==a.right_alias or any(p.resolve()==q.resolve() for p in a.left for q in a.right):
        raise ValueError("distinct reviewers and independently submitted files required")
    left=get_reviews(a.left,assignment);right=get_reviews(a.right,assignment)
    report=tabulate(assignment,left,right,a.reps,a.seed)
    write(a.output,dict(schema=SCHEMA,reviewer_aliases=[a.left_alias,a.right_alias],
        source_assignment_sha256=sha(a.assignment),reps=a.reps,seed=a.seed,metrics=report,
        provenance="Supplied submissions only; identity, authorship, and expertise are not verified by software.",
        notes=["Only yes/no pairs enter kappa; missing, unclear, and inapplicable count in coverage.",
               "Equal marginals with zero chance-corrected denominator yield null kappa.",
               "Bootstrap resamples entire historical-game clusters on definite paired items only.",
               "No test/qualification/reserve rows, machine labels, inferred human votes, or tie breaking."]))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_subparsers(dest="command",required=True)
    e=modes.add_parser("export")
    e.add_argument("--input",type=Path,required=True);e.add_argument("--output",type=Path,required=True)
    e.add_argument("--role",choices=sorted(ROLES),action="append",required=True)
    e.add_argument("--seed",required=True);e.add_argument("--reviewers",nargs=2,required=True)
    e.add_argument("--limit",type=int,default=0,help="0=all selected roles")
    g=modes.add_parser("agree")
    g.add_argument("--assignment",type=Path,required=True);g.add_argument("--output",type=Path,required=True)
    g.add_argument("--left",type=Path,nargs="+",required=True);g.add_argument("--right",type=Path,nargs="+",required=True)
    g.add_argument("--left-alias",required=True);g.add_argument("--right-alias",required=True)
    g.add_argument("--reps",type=int,default=2000);g.add_argument("--seed",type=int,default=8861)
    a=p.parse_args()
    if a.command=="export":
        if a.limit<0:p.error("limit must be >=0")
        export(a)
    else:
        if a.reps<1:p.error("reps must be positive")
        agree(a)
if __name__=="__main__":
    main()
