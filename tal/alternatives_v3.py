"""Aggregate-only offline alternative architecture benchmark on Tal games."""
import argparse
import json
from pathlib import Path
import random

import chess
import torch
from tal.train import download_games,tal_games
from tal.protocol import partition,fingerprint
from tal.adapters_v23 import choose_items,triples
from tal.history_v24 import post_opening_out_of_book
from tal.imitate import build_book

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--model",choices=["dsc","otter"],required=True)
    p.add_argument("--positions",type=int,default=2000)
    args=p.parse_args()
    torch.set_num_threads(2)
    train,val,test=partition(tal_games(download_games()))
    items=choose_items(val,args.positions,89)
    strict=post_opening_out_of_book(val,items,build_book(train))
    if args.model=="dsc":
        from chessds_dsc import DSC
        engine=DSC.load("dsc-79m",device="cpu")
        def predict(b,prior):
            return list(engine.predict(b,white_elo=2600,black_elo=2600,time_control="classical",rating_system="fide").moves)[:3]
        context="DSC 79M historical context, fixed 2600 FIDE classical"
    else:
        from otter_chess import OtterModel
        engine=OtterModel()
        def predict(b,prior):
            result=engine.predict(fen=b.fen(),player_elo=2600,opponent_elo=2600,
                                  history_moves=prior,time_control="5400+30",clock_fraction=0.5,top_k=3)
            return [x["move"] for x in result["moves"]]
        context="Otter; fixed 2600, illustrative classical clock (real clocks unavailable); domain mismatch likely"
    hit=[];top=[]
    for i,(gi,ply) in enumerate(items):
        prior=val[gi]["moves"][:ply]
        board=chess.Board()
        for u in prior: board.push_uci(u)
        actual=val[gi]["moves"][ply]
        legal={m.uci() for m in board.legal_moves}
        ranking=predict(board,prior)
        if not ranking or any(u not in legal for u in ranking):
            raise RuntimeError("Model returned invalid legal-move list")
        hit.append(float(ranking[0]==actual))
        top.append(float(actual in ranking))
        if (i+1)%200==0: print("Evaluated",i+1,flush=True)
    h=torch.tensor(hit); t=torch.tensor(top)
    seq=triples(items); seq_strict=seq[strict[seq].all(1)]
    report={"model":args.model,"context":context,"split_fingerprint":fingerprint(train,val,test),
            "positions":len(items),"top1":float(h.mean()),"top3":float(t.mean()),
            "three_consecutive":float(h[seq].prod(1).mean()),
            "strict_three_consecutive":float(h[seq_strict].prod(1).mean()),
            "strict_sequences":len(seq_strict),
            "note":"Existing development games only; external model pretraining overlap unknown. No promotion or move outputs."}
    Path("tal-v3-"+args.model+"-report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
