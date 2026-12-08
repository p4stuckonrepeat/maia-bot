"""Prepare and fingerprint a larger, strictly game/event-separated Tal score corpus."""
import argparse
from collections import Counter,defaultdict
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

import chess
import chess.pgn
from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for, RESULTS

ARCHIVE_SHA="4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd"
PICK_SOURCE="https://chessentials.com/mikhail-tal-best-games/"
# Public curator's game identities only, never commentary, annotations or lines.
PICKS=(("tolush",1957,True,None),("kobl",1957,True,None),("bobotsov",1958,False,None),
       ("smyslov",1959,True,None),("botvinnik",1960,True,1),("botvinnik",1960,False,6),
       ("hecht",1962,True,None),("portisch",1965,True,2),("stean",1975,True,None),
       ("hjartarson",1987,True,None))

def build(archive):
    raw=archive.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=ARCHIVE_SHA:raise ValueError("archive SHA mismatch")
    indexed={}; removed=Counter()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for entry in z.infolist():
            if not entry.filename.lower().endswith(".pgn"):continue
            if entry.file_size>50_000_000:raise ValueError("oversized PGN")
            f=io.StringIO(z.read(entry).decode("latin-1"))
            while (g:=chess.pgn.read_game(f)) is not None:
                try:
                    side_for(g,"Tal");moves=key(g)
                    date=g.headers["Date"]
                    if g.errors or g.headers["Result"] not in RESULTS or g.board().fen()!=chess.Board().fen() or not 20<=len(moves)<=240:
                        raise ValueError("malformed")
                    terminal=g.end().board().outcome(claim_draw=False)
                    if terminal and terminal.result()!=g.headers["Result"]:raise ValueError("result mismatch")
                except ValueError:
                    removed["invalid_or_out_of_scope"]+=1;continue
                if moves in indexed:removed["identical"]+=1
                indexed.setdefault(moves,g)
    ordered=sorted(indexed)
    unique=[k for i,k in enumerate(ordered) if i+1==len(ordered) or ordered[i+1][:len(k)]!=k]
    removed["truncated"]=len(ordered)-len(unique)
    unique.sort(key=lambda k:hashlib.sha256(("tal-v5-pilot-83 "+" ".join(k)).encode()).hexdigest())
    return [(k,indexed[k]) for k in unique],removed

def normalize(x):
    return "".join(re.findall(r"[a-z0-9]+",x.casefold()))

def opponent(g):
    side=side_for(g,"Tal")
    return g.headers["Black" if side else "White"].split(",")[0]

def encounter(g):
    h=g.headers
    dt=h["Date"];round_=h["Round"];event=normalize(h["Event"])
    if "?" in dt or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?",round_) or not event:
        return None
    return dt,event,normalize(opponent(g)),side_for(g,"Tal"),round_

def group(g):
    h=g.headers
    year=h["Date"][:4]
    event=normalize(h["Event"])
    if not event:return ("unknown_event",year,normalize(h["Site"]))
    return event,year,normalize(h["Site"])

def find_showcase(scores):
    result=[];labels=[]
    for opp,y,side,rn in PICKS:
        hits=[]
        for k,g in scores:
            rd=g.headers["Round"].split(".")[0]
            if str(y)==g.headers["Date"][:4] and side==side_for(g,"Tal") and opp in normalize(opponent(g)) and (rn is None or rd==str(rn)):
                hits.append((k,g))
        labels.append({"opponent":opp,"year":y,"tal_white":side,"round":rn,"candidates":len(hits)})
        if len(hits)==1:result.append(hits[0])
    return result,labels

def assign(scores,showcase):
    legacy={k for k,g in scores[:464]}
    show={k for k,g in showcase}; all_by_enc=defaultdict(list)
    for k,g in scores:
        e=encounter(g)
        if e is not None:all_by_enc[e].append(k)
    winners={max(v,key=lambda k:(len(k),k)) for v in all_by_enc.values() if len(v)>1}
    aliases=set().union(*(set(v) for v in all_by_enc.values() if len(v)>1))-winners
    # If any alias was already scored in prior work, quarantine its encounter too.
    prior_groups={e for e,ks in all_by_enc.items() if any(k in legacy for k in ks)}
    bu=defaultdict(list); quarantine=0
    for k,g in scores:
        if k in legacy or k in show or k in aliases or encounter(g) in prior_groups:
            quarantine+=1
            continue
        bu[group(g)].append((k,g))
    group_order=sorted(bu,key=lambda g:hashlib.sha256(("tal-v7-attack-83 "+repr(g)).encode()).hexdigest())
    out={n:[] for n in ("reserve","screen","dev","train")}
    groups={n:[] for n in out}
    sizes={"reserve":220,"screen":120,"dev":180}
    for gr in group_order:
        n=next((x for x in sizes if len(out[x])<sizes[x]),"train")
        out[n]+=bu[gr];groups[n].append(gr)
    if min(map(len,out.values()))<64:raise ValueError("insufficient independently grouped corpus")
    partitions=list(out)
    for i,n in enumerate(partitions):
        for other in partitions[i+1:]:
            if set(groups[n])&set(groups[other]) or overlap([k for k,g in out[n]],[k for k,g in out[other]]):
                raise ValueError("game or normalized event block collision")
    return out,groups,quarantine,len(aliases)

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--archive",type=Path,required=True)
    a.add_argument("--output",type=Path,required=True)
    a.add_argument("--comparison-pgn",type=Path,help="external source metadata/overlap audit only")
    q=a.parse_args()
    sc,drop=build(q.archive);celebrated,matched=find_showcase(sc)
    parts,groups,quarantine,aliases=assign(sc,celebrated)
    q.output.mkdir(parents=True,exist_ok=False)
    for name,games in (parts|{"showcase":celebrated}).items():
        with (q.output/(name+".pgn")).open("w") as f:
            for k,g in games:
                print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=f,end="\n\n")
    report={"archive":"https://www.pgnmentor.com/files.html","archive_sha256":ARCHIVE_SHA,
      "verified_distinct_completed_games":len(sc),"removed":dict(drop),"prior_score_games_excluded":464,
      "known_encounter_aliases_removed":aliases,"quarantined_total":quarantine,"curator_source":PICK_SOURCE,
      "curator_match":matched,"curator_games":len(celebrated),
      "parts":{n:{"games":len(v),"fingerprint":fingerprint([k for k,g in v]),
           "event_site_year_groups":len(groups[n]),
           "pgn_sha256":hashlib.sha256((q.output/(n+".pgn")).read_bytes()).hexdigest()}
               for n,v in parts.items()},
      "notes":["Strict on score and normalized event/site/year identities, not every possible alias.",
          "Upstream corpus overlap cannot be certified. Prior named studies and curator sample are excluded.",
          "Reserve generated and fingerprinted but quarantined from feature extraction, pilot fitting and scoring."]}
    if q.comparison_pgn:
        # Metadata and move-score hash only; not appended to fit or reserve.
        existing=set(k for k,g in sc); seen=set()
        with q.comparison_pgn.open(encoding="utf-8-sig",errors="replace") as f:
            while (g:=chess.pgn.read_game(f)) is not None:
                if not g.errors and g.headers["Result"] in RESULTS:
                    try:side_for(g,"Tal")
                    except ValueError:continue
                    seen.add(key(g))
        report["external_audit"]={"sha256":hashlib.sha256(q.comparison_pgn.read_bytes()).hexdigest(),
            "name":q.comparison_pgn.name,"completed_distinct":len(seen),"exact_overlaps":len(seen&existing),
            "potential_heading_or_record_variants_not_added":len(seen-existing)}
    (q.output/"manifest.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":main()
