"""Research corpus audit. Never redistributes source PGNs or annotation text."""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile

import chess
import chess.pgn
import requests
from tal.train import download_games, tal_games
from tal.protocol import partition, fingerprint

PLAYERS=("Alekhine","Bronstein","Shirov")
def signature(moves):
    return hashlib.sha256(" ".join(moves).encode()).hexdigest()

def download(name):
    url=f"https://www.pgnmentor.com/players/{name}.zip"
    r=requests.get(url,timeout=120,headers={"User-Agent":"Mozilla/5.0"})
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as archive:
        text="\n".join(archive.read(n).decode("latin-1") for n in archive.namelist() if n.lower().endswith(".pgn"))
    return text,{"url":url,"sha256":hashlib.sha256(r.content).hexdigest()}

def read_archive(text,player,exclude):
    stream=io.StringIO(text)
    seen=set()
    counts=Counter()
    games=[]
    while True:
        g=chess.pgn.read_game(stream)
        if g is None: break
        counts["parsed"]+=1
        names=[g.headers.get(x,"") for x in ("White","Black")]
        if g.errors or g.headers.get("SetUp")=="1" or g.headers.get("Variant"):
            counts["invalid_or_variant"]+=1
            continue
        sides=[i for i,n in enumerate(names) if re.match(r"^"+re.escape(player)+r"\b",n,re.I)]
        if len(sides)!=1: continue
        nodes=list(g.mainline())
        moves=[n.move.uci() for n in nodes]
        sig=signature(moves)
        if len(moves)<10 or sig in seen or sig in exclude or (player!="Tal" and any(re.match(r"^Tal\b",n,re.I) for n in names)):
            counts["excluded"]+=1
            continue
        seen.add(sig)
        counts["usable_games"]+=1
        color=sides[0]==0
        annotated=[]
        for i,node in enumerate(nodes):
            if (i%2==0)==color:
                counts["player_moves"]+=1
                if node.comment.strip() or node.nags:
                    counts["annotated_player_moves"]+=1
                    # Only structured annotation metadata; no prose redistribution.
                    annotated.append({"ply":i,"nags":sorted(node.nags),"has_comment":bool(node.comment.strip())})
        games.append({"moves":moves,"tal":color,"year":g.headers.get("Date","?")[:4],
                      "result":g.headers.get("Result","*"),"player":player,"annotations":annotated})
    return games,dict(counts)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--annotated-pgn",type=Path,help="Local PGN the researcher is authorized to use")
    a=p.parse_args()
    text=download_games()
    train,val,test=partition(tal_games(text))
    excluded={signature(g["moves"]) for g in val+test}
    report={"split_fingerprint":fingerprint(train,val,test),"players":{},
            "note":"Related-player games exclude Tal opponents and exact full-game duplicates from Tal validation/test. Near-duplicate screening and annotation rights review still required before training; no PGN text exported."}
    _,counts=read_archive(text,"Tal",excluded)
    report["players"]["Tal-training"]={"counts":counts}
    for player in PLAYERS:
        try:
            raw,src=download(player)
            games,counts=read_archive(raw,player,excluded)
            report["players"][player]={**src,"counts":counts}
        except Exception as exc:
            report["players"][player]={"error":str(exc)}
    if a.annotated_pgn:
        raw=a.annotated_pgn.read_text(encoding="utf-8-sig")
        _,counts=read_archive(raw,"Tal",excluded)
        report["annotated_source"]={"sha256":hashlib.sha256(a.annotated_pgn.read_bytes()).hexdigest(),"counts":counts}
    else:
        report["annotated_source"]={"status":"No separately authorized annotated PGN provided"}
    Path("tal-v3-corpus-report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    main()
