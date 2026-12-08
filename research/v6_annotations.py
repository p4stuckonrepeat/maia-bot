"""Validate structured concept annotations aligned to authorized completed PGNs.

No scraping or reproduction of copyrighted book prose. The JSON input is a
curated researcher-supplied label set; authorization/provenance is required.
"""
import argparse
import hashlib
import json
from pathlib import Path
import chess
from research.unseen_benchmark import read_games, key, fingerprint
from research.v6_style import concepts

LABELS={"initiative","compensation","quiet_preparation","coordination","king_weakness","counterattack","restraint","failed_attack","defense"}

def game_id(g):
    return hashlib.sha256(" ".join(key(g)).encode()).hexdigest()

def validate(games,records):
    archive={game_id(g):g for g in games}
    output=[];seen=set()
    for r in records:
        if not isinstance(r.get("source"),str) or not r["source"].strip() or not isinstance(r.get("permission"),str) or not r["permission"].strip():
            raise ValueError("source and permission statement required")
        g=archive.get(r["game_sha256"])
        if g is None:
            raise ValueError("unknown game")
        ply=r["ply"]
        moves=list(g.mainline_moves())
        if type(ply) is not int or not 0<=ply<len(moves):
            raise ValueError("invalid ply")
        labels=r["labels"]
        if not isinstance(labels,list) or not labels or not set(labels)<=LABELS:
            raise ValueError("invalid concepts")
        if (r["game_sha256"],ply) in seen:
            raise ValueError("duplicate annotation position")
        seen.add((r["game_sha256"],ply))
        b=g.board()
        for m in moves[:ply]:
            b.push(m)
        if moves[ply].uci()!=r["move"]:
            raise ValueError("annotation move mismatch")
        output.append({"game_sha256":r["game_sha256"],"ply":ply,"move":r["move"],"labels":sorted(set(labels)),
                       "source":r["source"],"permission":r["permission"],"observed_proxies":concepts(b,moves[ply])})
    return output

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--pgn",type=Path,required=True)
    a.add_argument("--labels",type=Path,required=True)
    a.add_argument("--output",type=Path,required=True)
    args=a.parse_args()
    games=list(read_games(args.pgn));raw=json.loads(args.labels.read_text())
    if not isinstance(raw,list) or not raw:
        raise ValueError("nonempty annotation records required")
    report={"corpus_fingerprint":fingerprint([key(g) for g in games]),"records":validate(games,raw),
            "note":"Permission statements are supplied by the researcher and must be independently checked. No annotation training has been performed."}
    with args.output.open("x") as f:
        json.dump(report,f,indent=2)
if __name__=="__main__":
    main()
