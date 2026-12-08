"""Generate matched, completed-game Tal/real-opponent data with pinned FP32 scores."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import chess.pgn
import numpy as np
import torch

from research import prepare_pilot
from research.unseen_benchmark import read_games, key, fingerprint, overlap, side_for
from research.v7_causal_benchmark import load_v6_adapter
from research.v7_counterfactual_data import SOURCE_SHA, digest, collect

def write_obj(path, obj):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)

def prepare(a):
    if digest(a.archive) != SOURCE_SHA:
        raise ValueError("PGN Mentor archive hash mismatch")
    root=a.output/"pilot"
    if not root.exists():
        native,argv=prepare_pilot.urlopen,sys.argv
        def local(request, **kwargs):
            if request.full_url!=prepare_pilot.SOURCE:
                raise ValueError("unexpected archive request")
            return a.archive.open("rb")
        try:
            prepare_pilot.urlopen=local
            sys.argv=["prepare_pilot","--output",str(root),"--train-games","416","--dev-games","48"]
            prepare_pilot.main()
        finally:
            prepare_pilot.urlopen,sys.argv=native,argv
    m=json.loads((root/"manifest.json").read_text())
    prior,screen=[list(read_games(root/(x+".pgn"))) for x in ("train","dev")]
    before,after=[key(g) for g in prior],[key(g) for g in screen]
    if (m["source_sha256"]!=SOURCE_SHA or len(before)!=416 or len(after)!=48 or len(set(before+after))!=464
            or m["train_fingerprint"]!=fingerprint(before) or m["dev_fingerprint"]!=fingerprint(after)
            or overlap(before,after)):
        raise ValueError("unexpected historical split")
    groups={"fit":list(enumerate(prior[:192])),"dev":list(enumerate(prior[192:224],192)),
            "screen":list(enumerate(screen,416))}
    ck=torch.load(a.v6_internal,map_location="cpu",weights_only=True)
    for name in groups:
        games=[g for _,g in groups[name]]
        if name!="screen" and ck[{"fit":"train","dev":"dev"}[name]+"_fingerprint"]!=fingerprint([key(g) for g in games]):
            raise ValueError("adapter provenance does not match source partition")
        with (a.output/(name+".pgn")).open("w") as f:
            for g in games:
                print(g.accept(chess.pgn.StringExporter(headers=True,variations=False,comments=False)),file=f,end="\n\n")
    return groups,m

def clean_name(name):
    return " ".join(name.split())

def game_rows(game_index,g):
    moves=key(g)
    game_id=hashlib.sha256(" ".join(moves).encode()).hexdigest()
    board,side=g.board(),side_for(g,"Tal")
    items=[]
    for ply,move in enumerate(g.mainline_moves()):
        tal=board.turn==side
        color="White" if board.turn else "Black"
        fen=board.fen()
        r={"game_id":game_id,"game_index":game_index,"ply":ply,"fen":fen,
           "fen_key":" ".join(fen.split()[:4]),"actual":move.uci(),"player":tal,
           "player_name":clean_name(g.headers[color]),"mover_white":bool(board.turn),"pair_id":None,
           "move_is_forced":board.legal_moves.count()==1}
        items.append((r,board.copy(stack=True)))
        board.push(move)
    return items

def choose(games, count_pairs, all_tal=False):
    for i,g in games:
        items=game_rows(i,g)
        eligible=[j for j,(r,b) in enumerate(items[:-1])
                  if r["player"] and r["ply"]>=20 and not r["move_is_forced"]
                  and not items[j+1][0]["move_is_forced"] and len(b.piece_map())>=14]
        if len(eligible)>count_pairs:
            eligible=[eligible[j] for j in np.linspace(0,len(eligible)-1,count_pairs+2,dtype=int)[1:-1]]
        keep=set()
        for j in eligible:
            first,second=items[j][0],items[j+1][0]
            assert first["player"] and not second["player"]
            pair_id=f'{first["game_id"]}:{first["ply"]}'
            first["pair_id"]=second["pair_id"]=pair_id
            keep.update((j,j+1))
        for j,(r,b) in enumerate(items):
            if j in keep or (all_tal and r["player"]):
                yield r,b

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("archive","assets","v6-internal","output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--threads",type=int,default=5)
    p.add_argument("--batch",type=int,default=24)
    p.add_argument("--fit-games",type=int,default=120)
    p.add_argument("--fit-pairs",type=int,default=5)
    p.add_argument("--dev-pairs",type=int,default=6)
    p.add_argument("--screen-pairs",type=int,default=5)
    p.add_argument("--order",default="fit,dev,screen")
    p.add_argument("--prepare-only",action="store_true")
    a=p.parse_args()
    if not 120<=a.fit_games<=192:
        p.error("fit-games must be 120–192")
    if min(a.threads,a.batch,a.fit_pairs,a.dev_pairs,a.screen_pairs)<1:
        p.error("positive arguments required")
    a.output.mkdir(parents=True,exist_ok=True)
    groups,pilot=prepare(a)
    from assets import EXPECTED
    report={"source_sha256":SOURCE_SHA,"checkpoint_sha256":digest(a.v6_internal),
        "foundation_assets":EXPECTED,"pilot":pilot,
        "parts":{n:{"games":len(g),"fingerprint":fingerprint([key(x) for _,x in g])} for n,g in groups.items()},
        "defaults":{"fit_games":a.fit_games,"fit_pairs":a.fit_pairs,"dev_pairs":a.dev_pairs,"screen_pairs":a.screen_pairs},
        "sampling":"first 192 fit, next 32 dev, screen 416:464. Fit games evenly spaced. Samples pair Tal and immediate opposing reply; Tal ply at least 20, at least 14 pieces; both decisions non-forced. Screen includes every historical Tal turn.",
        "score_semantics":"sorted legal UCI-aligned full-FP32 log-softmax; shared prefix, verified against native predict_batch",
        "scope":"exploratory game-disjoint screen; foundation pretraining overlap unknown; no live play"}
    write_obj(a.output/"manifest.json",report)
    if a.prepare_only: return
    from server import FrozenPolicy
    ref=FrozenPolicy(a.assets,a.threads)
    load_v6_adapter(ref,a.v6_internal)
    for name in a.order.split(","):
        g=groups[name]
        limits={"fit":a.fit_pairs,"dev":a.dev_pairs,"screen":a.screen_pairs}
        if name=="fit":
            # Replace a chosen game that has no qualifying pair with a reserve slot.
            # This keeps the number of participating completed games equal to the fixed budget.
            indices=np.linspace(0,len(g)-1,a.fit_games,dtype=int).tolist()
            indices.extend(i for i in range(len(g)) if i not in set(indices))
            items=[]
            active=0
            for i in indices:
                gs=list(choose([g[i]],limits[name]))
                if gs:
                    items.extend(gs); active+=1
                if active==a.fit_games: break
            if active!=a.fit_games: raise ValueError("insufficient eligible completed games")
            items.sort(key=lambda z:(z[0]["game_index"],z[0]["ply"]))
        else:
            items=list(choose(g,limits[name],all_tal=name=="screen"))
        result=collect(a,ref,items,a.output/(name+".jsonl"))
        result.update(games=len({r["game_id"] for r,_ in items}),tal=sum(r["player"] for r,_ in items),
                      opponent=sum(not r["player"] for r,_ in items),
                      pairs=len({r["pair_id"] for r,_ in items if r["pair_id"] is not None}))
        write_obj(a.output/(name+".done.json"),result)
        print(name,result,flush=True)

if __name__=="__main__":
    main()
