"""Evaluate only the validation-selected v2 candidate against fresh Maia.
No network training and no promotion of checkpoints in this script."""
import argparse
from collections import Counter, defaultdict
import json
import random
from pathlib import Path
import chess
import torch
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, accuracy, download_games, forward, loader, tal_games
from tal.protocol import partition, fingerprint
from tal.imitate import build_book, key

def select(root):
    candidates = []
    for p in Path(root).glob("**/tal-info.json"):
        info = json.loads(p.read_text())
        if info.get("protocol") != "v2" or info.get("positions_trained", 0) <= 0:
            continue
        model = p.parent / "candidate.pt"
        if model.is_file():
            candidates.append((info, model))
    if not candidates:
        raise RuntimeError("No completed candidates")
    if len({c[0]["split_fingerprint"] for c in candidates}) != 1:
        raise RuntimeError("Candidates used different game splits")
    candidates.sort(key=lambda c: (-c[0]["after"], c[0]["train_blocks"], c[0]["learning_rate"]))
    return candidates

def era(g):
    try:
        y = int(g.get("year", "?"))
    except ValueError:
        return "unknown"
    return "pre-1960" if y < 1960 else "1960-61" if y < 1962 else "1962-71" if y < 1972 else "1972+"

def evaluate(model, enc, games, items, book):
    totals = defaultdict(Counter)
    matches = {}
    off = 0
    with torch.no_grad():
        model.eval()
        for start in range(0, len(items), 64):
            batch = items[start:start+64]
            t,m,y,_ = enc.batch(games,batch)
            if len(y) != len(batch):
                raise RuntimeError("Unexpected missing move encoding")
            lm,_ = forward(model,t,m)
            top = lm.topk(3,dim=-1).indices.cpu().tolist()
            for (gi,ply), actual, ranked in zip(batch,y.cpu().tolist(),top):
                g=games[gi]
                b=chess.Board()
                for u in g["moves"][:ply]:
                    b.push_uci(u)
                choices=book["white" if g["tal"] else "black"].get(key(b),{})
                covered=bool(choices)
                hit=ranked[0]==actual
                mixed=(max(choices,key=choices.get)==g["moves"][ply]) if covered else hit
                phase="opening" if ply<30 else "endgame" if sum(p.piece_type not in (chess.PAWN,chess.KING) for p in b.piece_map().values())<=6 else "middlegame"
                for group in ("all",phase,"era:"+era(g),"book-covered" if covered else "out-of-book"):
                    c=totals[group]
                    c["n"]+=1; c["top1"]+=hit; c["top3"]+=actual in ranked; c["book_plus_model"]+=mixed
                matches[gi,ply]=hit
    for (gi,ply), hit in matches.items():
        if (gi,ply+2) in matches and (gi,ply+4) in matches:
            totals["three-consecutive-decisions"]["n"]+=1
            totals["three-consecutive-decisions"]["top1"]+=bool(hit and matches[gi,ply+2] and matches[gi,ply+4])
    return {k:dict(v) for k,v in totals.items()}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--candidates",required=True)
    p.add_argument("--positions",type=int,default=2000)
    p.add_argument("--out",default="benchmark-v2.json")
    args=p.parse_args()
    candidates=select(args.candidates)
    chosen,path=candidates[0]
    train,val,test=partition(tal_games(download_games()))
    if fingerprint(train,val,test)!=chosen["split_fingerprint"]:
        raise RuntimeError("Archive differs from training split")
    # Sample whole game prefixes so consecutive-decision evaluation is possible.
    order=list(range(len(test))); random.Random(17).shuffle(order)
    items=[]
    for gi in order:
        items.extend((gi,ply) for ply in range(len(test[gi]["moves"])) if (ply%2==0)==bool(test[gi]["tal"]))
        if len(items)>=args.positions: break
    if not items: raise RuntimeError("Empty test")
    book=build_book(train)
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    enc=Encoder(eng)
    baseline=evaluate(eng.model,enc,test,items,book)
    ck=torch.load(path,map_location=DEVICE,weights_only=True)
    eng.model.load_state_dict(ck["model_state_dict"])
    tuned=evaluate(eng.model,enc,test,items,book)
    report={"selection":chosen,"validation_candidates":[c[0] for c in candidates],
            "test_games":len({i for i,_ in items}),"baseline":baseline,"candidate":tuned,
            "note":"Teacher-forced predictions on historical game prefixes, not autonomous combination rollouts. Book built from training games only. Existing production checkpoint is not a clean comparator because its training provenance may overlap."}
    Path(args.out).write_text(json.dumps(report,indent=2))
    print("Selected:",path)
    for name in ("all","opening","middlegame","endgame","out-of-book","three-consecutive-decisions"):
        if name in tuned:
            a,b=baseline[name],tuned[name]
            print(f"{name}: {a['top1']/a['n']:.1%} -> {b['top1']/b['n']:.1%} (n={b['n']})")

if __name__=="__main__": main()
