"""Bounded offline cross-grandmaster transfer-learning pilot."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import zipfile
from urllib.request import Request,urlopen
import chess
import chess.pgn
import torch

from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for, RESULTS
from research.v6_internal import LoRA, cache, evaluate, fit, snapshot, restore

PLAYERS=("Alekhine","Bronstein","Shirov","Kasparov","Karpov","Petrosian")

def get_games(name,excluded,limit):
    url=f"https://www.pgnmentor.com/players/{name}.zip"
    with urlopen(Request(url,headers={"User-Agent":"Historical chess research/1.0"}),timeout=120) as r:
        raw=r.read(25_000_001)
    if len(raw)>25_000_000:
        raise ValueError("archive too large")
    seen={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for entry in z.infolist():
            if not entry.filename.lower().endswith(".pgn"):
                continue
            if entry.file_size>50_000_000:
                raise ValueError("PGN too large")
            f=io.StringIO(z.read(entry).decode("latin-1"))
            while (g:=chess.pgn.read_game(f)) is not None:
                try:
                    side_for(g,name)
                except ValueError:
                    continue
                moves=key(g)
                if g.errors or g.headers.get("Result") not in RESULTS or g.board().fen()!=chess.Board().fen() or not 20<=len(moves)<=240:
                    continue
                # Exclude games involving Tal to reduce contamination of target tests.
                if any("tal," in g.headers.get(side,"").casefold() or g.headers.get(side,"").casefold()=="tal" for side in ("White","Black")):
                    continue
                seen.setdefault(moves,g)
    ordered=sorted(seen,key=lambda k:hashlib.sha256(("v6-transfer "+" ".join(k)).encode()).hexdigest())
    chosen=[]
    for k in ordered:
        if overlap(excluded,[k]):
            continue
        g=seen[k]
        g.headers["ResearchPlayer"]=name
        chosen.append(g);excluded.append(k)
        if len(chosen)==limit:
            break
    if len(chosen)<limit:
        raise ValueError(f"{name}: insufficient verified games")
    return chosen,{"source":url,"sha256":hashlib.sha256(raw).hexdigest(),"games":len(chosen),"fingerprint":fingerprint([key(g) for g in chosen])}

def main():
    a=argparse.ArgumentParser(description=__doc__)
    for n in ("assets","train-pgn","dev-pgn","output"):
        a.add_argument("--"+n,type=Path,required=True)
    a.add_argument("--games-per-player",type=int,default=16)
    args=a.parse_args()
    if not 4<=args.games_per_player<=64:
        a.error("invalid pilot budget")
    tr=list(read_games(args.train_pgn));dv=list(read_games(args.dev_pgn))
    excluded=[key(g) for g in tr+dv]
    transfer=[];sources={}
    for name in PLAYERS:
        try:
            games,meta=get_games(name,excluded,args.games_per_player)
        except Exception as e:
            sources[name]={"error":str(e)}
            print(name,str(e),flush=True)
            continue
        transfer.extend(games);sources[name]=meta
    if len(transfer)<32:
        raise ValueError("insufficient transfer corpus")
    from server import FrozenPolicy
    dsc=FrozenPolicy(args.assets,2).model;net=dsc.model
    net.requires_grad_(False)
    tc=cache(dsc,tr,8,2);dc=cache(dsc,dv,8,2);xc=cache(dsc,transfer,8,2)
    torch.manual_seed(83)
    for block in net.blocks[-2:]:
        for name in ("qkv","proj","fc1","fc2"):
            setattr(block,name,LoRA(getattr(block,name),8))
    init=snapshot(net)
    args.output.mkdir(parents=True,exist_ok=False)
    report={"baseline":evaluate(net,dc,2),"sources":sources,"transfer_games":len(transfer),
            "train_fingerprint":fingerprint([key(g) for g in tr]),"dev_fingerprint":fingerprint([key(g) for g in dv]),
            "candidates":{},"note":"Exploratory transfer, not proof of preserved historical identity; development selection only."}
    for label,pretrain in (("tal_only",False),("transfer_then_tal",True)):
        restore(net,init)
        if pretrain:
            # One source-data pass with target development selection; no held-out test used.
            state,pre=fit(net,xc,dc,1,0.,83,2)
            restore(net,state)
            report["pretraining"]=pre
        state,result=fit(net,tc,dc,3,0.,83,2)
        report["candidates"][label]=result
        torch.save({"lora":state,"rank":8,"depth":2,"train_fingerprint":report["train_fingerprint"],
                    "dev_fingerprint":report["dev_fingerprint"]},args.output/(label+".pt"))
        (args.output/"development.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
