"""Prepare bounded exploratory historical-game corpora from public game scores.

Only mainline moves and standard identifying PGN headers are retained.
The unselected games are not certified independent of prior research.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile
from urllib.request import Request, urlopen

import chess
import chess.pgn
from research.unseen_benchmark import key, fingerprint, overlap, side_for, RESULTS

SOURCE="https://www.pgnmentor.com/players/Tal.zip"

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--train-games",type=int,default=64)
    p.add_argument("--dev-games",type=int,default=16)
    a=p.parse_args()
    if min(a.train_games,a.dev_games)<1:
        p.error("positive game counts required")
    with urlopen(Request(SOURCE,headers={"User-Agent":"Historical chess research/1.0"}),timeout=120) as response:
        raw=response.read(25_000_001)
    if len(raw)>25_000_000:
        raise ValueError("archive too large")
    seen={}; skipped=0
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for entry in z.infolist():
            if not entry.filename.lower().endswith(".pgn"):
                continue
            if entry.file_size>50_000_000:
                raise ValueError("PGN too large")
            f=io.StringIO(z.read(entry).decode("latin-1"))
            while (g:=chess.pgn.read_game(f)) is not None:
                try:
                    side_for(g,"Tal")
                    moves=key(g)
                    if g.errors or g.headers.get("Result") not in RESULTS or g.board().fen()!=chess.Board().fen() or len(moves)<20 or len(moves)>240:
                        raise ValueError("invalid pilot game")
                    final=g.end().board().outcome(claim_draw=False)
                    if final and final.result()!=g.headers["Result"]:
                        raise ValueError("result mismatch")
                except ValueError:
                    skipped+=1
                    continue
                seen.setdefault(moves,g)
    # Lexicographic adjacent-prefix elimination keeps the longer version.
    keys=sorted(seen)
    unique=[k for i,k in enumerate(keys) if i+1==len(keys) or keys[i+1][:len(k)]!=k]
    unique.sort(key=lambda k:hashlib.sha256(("tal-v5-pilot-83 "+" ".join(k)).encode()).hexdigest())
    n=a.train_games+a.dev_games
    if len(unique)<n:
        raise ValueError("not enough valid historical games")
    tr=unique[:a.train_games];dv=unique[a.train_games:n]
    if overlap(tr,dv):
        raise ValueError("corpus overlap")
    a.output.mkdir(parents=True,exist_ok=False)
    for name,keys in [("train",tr),("dev",dv)]:
        with (a.output/(name+".pgn")).open("w",encoding="utf-8") as f:
            for k in keys:
                print(seen[k].accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=f,end="\n\n")
    report={"source":SOURCE,"source_sha256":hashlib.sha256(raw).hexdigest(),
            "valid_distinct_games":len(unique),"skipped":skipped,"train_games":len(tr),"dev_games":len(dv),
            "train_fingerprint":fingerprint(tr),"dev_fingerprint":fingerprint(dv),
            "note":"Exploratory adaptation split, not an untouched final test or proof of pretraining non-overlap."}
    (a.output/"manifest.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    main()
