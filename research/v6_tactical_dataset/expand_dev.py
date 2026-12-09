"""Targeted archival mining restricted to already published development games."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import io
import json
from pathlib import Path
import zipfile

from tal.protocol import game_id
from research.v6_independent.split_guard import ARCHIVE, digest, games, identify
from research.v6_tactical_dataset import extract
from research.v6_tactical_dataset.adjudicate import validate

PUBLIC_SHA="f5aa32979105d1cb2a2f5526dca16dc7e62c4cb97ef10bab4f9642548e1df634"
TAGS=extract.MAIN_TAGS
HORIZONS=(2,4,8,12,16)

def key(r):
    return " ".join(r["fen"].split()[:4])

def sustained(r):
    h=r["observed"]["horizons"]
    return sum(1 for n in HORIZONS if h.get(str(n),{}).get("delta_material_cp",0)<=-200)

def priority(r,tag):
    risk=max((a["cheap_loss_cp"] for a in r["alternatives"] if a["kind"]=="tempting_offer"),default=0)
    # Prioritize actual observed extended loss and rare defensive/combination tags.
    # No learned probabilities or engine outcomes participate.
    primary=sustained(r) if tag=="observed_material_offer" else int(risk>=200) if tag=="declined_risk" else 0
    return (-primary,extract.token("expanded-development-v1",tag,r["id"]))

def choose(rows,old,limit,cap):
    blocked={key(r) for r in old};used={r["id"] for r in old}
    per=Counter();chosen=[]; strata=Counter()
    pools={t:sorted((r for r in rows if t in r["tags"]),key=lambda r:priority(r,t)) for t in TAGS}
    while len(chosen)<limit:
        progress=False
        for t in TAGS:
            if len(chosen)>=limit:break
            pool=pools[t]
            while pool:
                r=pool.pop(0)
                if r["id"] in used or key(r) in blocked or per[r["game_id"]]>=cap:continue
                chosen.append({**r,"primary_stratum":t})
                used.add(r["id"]);blocked.add(key(r));per[r["game_id"]]+=1;strata[t]+=1
                progress=True;break
        if not progress:break
    return chosen,dict(strata)

def mine(a):
    if digest(a.archive)!=ARCHIVE or digest(a.public)!=PUBLIC_SHA or digest(a.book)!=extract.BOOK_SHA:
        raise ValueError("unverified development inputs")
    old=[json.loads(line) for line in a.public.read_text().splitlines()]
    if len(old)!=56 or any(r["split"]!="development" for r in old):
        raise ValueError("only the frozen public development fixtures are allowed")
    for r in old:validate(r)
    allowed={r["game_id"] for r in old}
    if len(allowed)!=22:raise ValueError("published development game count mismatch")
    book=json.loads(a.book.read_text())
    seen=set();rows=[];skips=0
    with zipfile.ZipFile(a.archive) as z:
        members=[p for p in z.infolist() if p.filename.lower().endswith(".pgn")]
        if len(members)!=1 or members[0].file_size>50_000_000:raise ValueError("archive format")
        for g in games(io.StringIO(z.read(members[0]).decode("latin-1"))):
            info=identify(g)
            if info is None:continue
            gid=game_id(info)
            if gid not in allowed or gid in seen:continue
            verified,new,skip=extract.rows_from_game(g,"development",book)
            if verified!=gid:raise ValueError("game ID mismatch")
            indexed={r["id"]:r for r in new}
            for prev in old:
                if prev["game_id"]==gid:
                    found=indexed.get(prev["id"])
                    if found is None or any(prev[k]!=found[k] for k in ("history","fen","actual")):
                        raise ValueError("archive does not reconstruct published fixture")
            seen.add(gid);rows.extend(new);skips+=skip
    if seen!=allowed:raise ValueError("missing development scores")
    panel,primary=choose(rows,old,a.limit,a.per_game)
    if not panel:raise ValueError("no novel fixtures")
    a.out.mkdir(parents=True,exist_ok=False)
    p=a.out/"expanded-development.jsonl"
    with p.open("x") as f:
        for r in panel:
            validate(r);f.write(json.dumps(r,separators=(",",":"),allow_nan=False)+"\n")
    report={"scope":"development-only enrichment; same already exposed games",
            "source_games":len(seen),"old_cases_excluded":len(old),"eligible_positions":len(rows),
            "new_cases":len(panel),"new_case_games":len({r["game_id"] for r in panel}),
            "excluded_book_positions":skips,"primary_strata":primary,
            "descriptive_tags":dict(Counter(t for r in panel for t in r["tags"])),
            "observed_loss_at_three_or_more_horizons":sum(sustained(r)>=3 for r in panel),
            "fixture_sha256":digest(p),"archive_sha256":ARCHIVE,
            "limitations":["Game-level dependence on the original development set; not a new held-out sample.",
                           "Only the 22 already published development game IDs are admitted.",
                           "Motif tags and observed deficits do not establish tactical soundness.",
                           "No qualification or older reserve rows reconstructed for evaluation."]}
    (a.out/"mining.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2),flush=True)

def summarize(a):
    rs=[json.loads(l) for l in a.fixtures.read_text().splitlines()]
    js={r["id"]:r for r in map(json.loads,a.adjudication.read_text().splitlines())}
    if len(rs)!=len(js) or {r["id"] for r in rs}!=set(js):raise ValueError("adjudication join mismatch")
    meta=json.loads((a.adjudication.parent/"report.json").read_text())
    if meta["fixture_sha256"]!=digest(a.fixtures) or meta["adjudication_sha256"]!=digest(a.adjudication):
        raise ValueError("adjudication fingerprint mismatch")
    by=defaultdict(Counter); strict=Counter(); labels=[]
    for r in rs:
        j=js[r["id"]]
        if r["split"]!="development" or j["split"]!="development" or r["game_id"]!=j["game_id"]:
            raise ValueError("nondevelopment or mismatched verdict")
        h=j["alternatives"][r["actual"]]
        for tag in r["tags"]:
            by[tag]["descriptive"]+=1
            by[tag]["historical_viable"]+=int(h["quality"]=="viable")
            by[tag]["historical_refuted"]+=int(h["quality"]=="refuted")
            by[tag]["historical_uncertain"]+=int(h["quality"]=="uncertain")
            by[tag]["strict_h6_compensation"]+=int(h["compensation_h6"])
        strict["historical_compensation_h6"]+=int(h["compensation_h6"])
        strict["historical_compensation_h4"]+=int(h["compensation_h4"])
        strict["historical_refuted_risk"]+=int(h["label"]=="refuted_material_risk")
        hard=[v for v in j["alternatives"].values() if v["kind"]=="tempting_offer" and v["quality"]=="refuted"]
        strict["viable_history_vs_refuted_offer"]+=int(h["quality"]=="viable" and bool(hard))
        strict["viable_history_vs_refuted_material_risk"]+=int(h["quality"]=="viable" and any(v["label"]=="refuted_material_risk" for v in hard))
        # Publish only labels for fixed historical/registered candidate kinds;
        # no engine-selected moves, principal variations, or model move outputs.
        labels.append({"id":r["id"],"game_id":r["game_id"],"historical_quality":h["quality"],
                       "historical_risk_label":h["label"],"historical_compensation_h6":h["compensation_h6"],
                       "alternatives":[{"kind":v["kind"],"quality":v["quality"],"label":v["label"],
                                        "compensation_h6":v["compensation_h6"],"censoring":v["censoring"]}
                                       for v in j["alternatives"].values()]})
    report={"scope":"new development cases only","cases":len(rs),"games":len({r["game_id"] for r in rs}),
            "by_motif":{t:dict(by[t]) for t in TAGS},"strict_counts":dict(strict),
            "budget":meta["budgets"],"fixture_sha256":digest(a.fixtures),
            "limitations":["Viable tagged positions are not proof that the tagged motif is the reason for the move.",
                           "Original 2/4/6-ply risk and interval gates remain unchanged.",
                           "No human expert votes; finite engine labels are not expert verification.",
                           "Correlated development cases; do not use as a final qualification set."]}
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/"coverage.json").write_text(json.dumps(report,indent=2)+"\n")
    (a.out/"candidate-labels.jsonl").write_text("".join(json.dumps(r,separators=(",",":"))+"\n" for r in labels))
    print(json.dumps(report,indent=2),flush=True)

def main():
    q=argparse.ArgumentParser(description=__doc__);sub=q.add_subparsers(dest="cmd",required=True)
    m=sub.add_parser("mine")
    for k in ("archive","public","book","out"):m.add_argument("--"+k,type=Path,required=True)
    m.add_argument("--limit",type=int,default=352);m.add_argument("--per-game",type=int,default=16)
    s=sub.add_parser("summarize")
    for k in ("fixtures","adjudication","out"):s.add_argument("--"+k,type=Path,required=True)
    a=q.parse_args()
    if a.cmd=="mine":
        if not 1<=a.limit<=352 or not 1<=a.per_game<=16: q.error("bounded development mining")
        mine(a)
    else:summarize(a)
if __name__=="__main__":main()
