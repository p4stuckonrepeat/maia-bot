"""Offline historical game-level behavior audit, never returns move recommendations."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

import chess
import torch
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games, forward
from tal.protocol import partition, fingerprint
from tal.history_v24 import HistoryAdapter
from tal.imitate import build_book, key
from tal.motif_audit_v22 import labels

def summarize(moves,color,book):
    b=chess.Board()
    line=[chess.Move.from_uci(x) for x in moves]
    c=Counter()
    for i,m in enumerate(line):
        if b.turn==color:
            c["decisions"]+=1
            if i<30:
                c["opening_decisions"]+=1
                entries=book["white" if color else "black"].get(key(b),{})
                c["repertoire_matches"]+=int(m.uci() in entries)
            else:
                c["post_opening_decisions"]+=1
                for motif in labels(b,line[i:i+3]):
                    c[motif]+=1
        b.push(m)
    c["plies"]=len(line)
    c["terminal"]=int(b.is_game_over(claim_draw=True))
    return c

@torch.no_grad()
def rollout(model,enc,history,seed,color,rng,max_plies):
    b=chess.Board()
    moves=[]
    zhist=[]
    masks=[]
    targets=[]
    for u in seed:
        b.push_uci(u)
        moves.append(u)
    # Reconstruct preceding player decisions from the opening seed.
    def encode_position(prefix,board):
        legal=list(board.legal_moves)
        g={"moves":prefix+[legal[0].uci()],"tal":board.turn,"result":"*"}
        t,m,_,_=enc.batch([g],[(0,len(prefix))])
        logits,_=forward(model,t,m)
        return logits[0],m[0]
    def index(board,move):
        from maia3.utils import mirror_move
        u=move.uci()
        return enc.all_moves_dict[u if board.turn else mirror_move(u)]
    if history is not None:
        replay=chess.Board()
        prefix=[]
        for u in seed:
            move=chess.Move.from_uci(u)
            if replay.turn==color:
                z,m=encode_position(prefix,replay)
                zhist.append(z);masks.append(m);targets.append(index(replay,move))
            replay.push(move);prefix.append(u)
    while len(moves)<max_plies and not b.is_game_over(claim_draw=True):
        z,m=encode_position(moves,b)
        if history is not None and b.turn==color:
            zhist.append(z);masks.append(m)
            placeholder=torch.tensor(targets+[0],device=DEVICE)
            z=history(torch.stack(zhist),torch.stack(masks),placeholder)[-1]
        legal=list(b.legal_moves)
        ids=[index(b,x) for x in legal]
        probs=torch.softmax(z[ids],dim=0).cpu().tolist()
        move=rng.choices(legal,weights=probs,k=1)[0]
        if history is not None and b.turn==color:
            targets.append(index(b,move))
        moves.append(move.uci())
        b.push(move)
    return moves

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reference",required=True)
    p.add_argument("--history",required=True)
    p.add_argument("--games",type=int,default=12)
    p.add_argument("--max-plies",type=int,default=140)
    a=p.parse_args()
    torch.set_num_threads(2)
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    book=build_book(train)
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    ck=torch.load(a.reference,map_location=DEVICE,weights_only=True)
    hc=torch.load(a.history,map_location=DEVICE,weights_only=True)
    if ck["info"].get("split_fingerprint")!=manifest or hc["split_fingerprint"]!=manifest:
        raise RuntimeError("Dataset split mismatch")
    eng.model.load_state_dict(ck["model_state_dict"])
    eng.model.eval()
    enc=Encoder(eng)
    moves=hc["state"]["output.weight"].shape[0]
    hidden=hc["state"]["output.weight"].shape[1]
    hist=HistoryAdapter(moves,hidden).to(DEVICE)
    hist.load_state_dict(hc["state"])
    hist.eval()
    games=[g for g in val if len(g["moves"])>=40]
    random.Random(111).shuffle(games)
    records={"historical":[],"v2.1_sampled":[],"v2.4_sampled":[]}
    for i,g in enumerate(games[:a.games]):
        records["historical"].append(dict(summarize(g["moves"][:a.max_plies],g["tal"],book)))
        for name,adapter in (("v2.1_sampled",None),("v2.4_sampled",hist)):
            line=rollout(eng.model,enc,adapter,g["moves"][:8],g["tal"],random.Random(200+i),a.max_plies)
            records[name].append(dict(summarize(line,g["tal"],book)))
        print("Completed paired game",i+1,flush=True)
    totals={}
    for name,rows in records.items():
        counts=Counter()
        for row in rows: counts.update(row)
        total=dict(counts)
        total["games"]=len(rows)
        total["rates_per_100_post_opening_decisions"]={k:100*v/max(1,counts["post_opening_decisions"])
            for k,v in counts.items() if k not in {"decisions","post_opening_decisions","opening_decisions","repertoire_matches","plies","terminal"}}
        totals[name]=total
    report={"split_fingerprint":manifest,"aggregates":totals,
            "note":"Small exploratory seeded rollouts against the same v2.1 policy; historical opponents differ, games can reach ply cap. Motif counts are proxies, not judgments of intent or soundness. Only aggregate behavior exported; no move recommendations."}
    Path("tal-v3-behavior-report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    main()
