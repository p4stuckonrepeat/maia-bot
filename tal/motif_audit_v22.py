"""Offline historical Tal style audit; no live position service or deployment."""
import argparse
from collections import defaultdict, Counter
import json
from pathlib import Path
import random

import chess
import torch
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games, forward
from tal.protocol import partition, fingerprint

VALUES = {chess.PAWN:1, chess.KNIGHT:3, chess.BISHOP:3, chess.ROOK:5,
          chess.QUEEN:9, chess.KING:0}

def material(board, color):
    return sum(VALUES[p.piece_type] * (1 if p.color == color else -1)
               for p in board.piece_map().values())

def pressure(board, color):
    king = board.king(not color)
    if king is None:
        return 0
    zone = chess.SquareSet(chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king])
    return sum(len(board.attackers(color, sq)) for sq in zone)

def labels(board, line):
    """Describe historical continuations, not objective move quality."""
    move = line[0]
    me = board.turn
    groups = []
    check = board.gives_check(move)
    capture = board.is_capture(move)
    if check:
        groups.append("check")
    if capture:
        groups.append("capture")
    if board.is_check():
        groups.append("defensive_response")
    if len(line) >= 3:
        b = board.copy(stack=False)
        start = material(b, me)
        old_pressure = pressure(b, me)
        piece = b.piece_type_at(move.from_square)
        b.push(move)
        gain = pressure(b, me) - old_pressure
        offered_piece_taken = b.is_capture(line[1]) and line[1].to_square == move.to_square
        b.push(line[1])
        debt = material(b, me) - start
        next_check = b.gives_check(line[2])
        b.push(line[2])
        if debt <= -2 and material(b, me) - start <= -2:
            groups.append("persistent_material_loss")
            if offered_piece_taken and piece in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
                groups.append("direct_piece_offer_proxy")
        if not check and not capture and gain > 0 and next_check:
            groups.append("quiet_pressure_then_check")
        if check and next_check:
            groups.append("consecutive_checks")
    return groups

def collect(games, limit):
    pools = defaultdict(list)
    for gi,g in enumerate(games):
        b = chess.Board()
        moves = [chess.Move.from_uci(u) for u in g["moves"]]
        for ply,m in enumerate(moves):
            if b.turn == g["tal"] and ply >= 20:
                for group in labels(b, moves[ply:ply+3]):
                    pools[group].append((gi,ply))
            b.push(m)
    selected = defaultdict(list)
    counts = {}
    for group, items in sorted(pools.items()):
        counts[group] = len(items)
        random.Random(37).shuffle(items)
        for key in items[:limit]:
            selected[key].append(group)
    return selected, counts

def score(model, enc, games, selected):
    counts = defaultdict(Counter)
    items = sorted(selected)
    model.eval()
    with torch.no_grad():
        for i in range(0,len(items),64):
            batch = items[i:i+64]
            t,m,y,_ = enc.batch(games,batch)
            if len(y) != len(batch):
                raise RuntimeError("Missing move encoding")
            lm,_ = forward(model,t,m)
            actual = lm.gather(1,y[:,None])
            # Resolve exact-match metrics consistently with the main benchmark.
            top = lm.topk(3, dim=1).indices
            top1 = (top[:, 0] == y).cpu().tolist()
            top3 = (top == y[:, None]).any(1).cpu().tolist()
            ranks = (lm > actual).sum(1).cpu().tolist()
            for item,rank,hit1,hit3 in zip(batch,ranks,top1,top3):
                for group in selected[item]:
                    c=counts[group]
                    c["n"] += 1
                    c["top1"] += int(hit1)
                    c["top3"] += int(hit3)
                    c["reciprocal_rank_sum"] += 1/(rank+1)
    return {k:dict(v) for k,v in counts.items()}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--reference", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--per-group", type=int, default=400)
    a=p.parse_args()
    train,val,test=partition(tal_games(download_games()))
    manifest=fingerprint(train,val,test)
    items,available=collect(val,a.per_group)
    if not items:
        raise RuntimeError("No motif examples")
    eng=Maia3UCIEngine(parse_args(["--model","maia3-79m","--device",DEVICE]))
    eng.ensure_model_loaded()
    enc=Encoder(eng)
    paths=[("v2.1-reference",Path(a.reference))]
    paths += [(f.parent.name,f) for f in sorted(Path(a.candidates).glob("**/candidate.pt"))]
    if len(paths)!=3:
        raise RuntimeError("Expected reference and both research candidates")
    report={"split":"existing validation/development", "available":available,
            "unique_positions_sampled":len(items), "models":{},
            "limitations":"Historical continuations are teacher-forced; Direct piece offers are a proxy, not verified intentional or sound sacrifices; persistent material loss also includes unrelated blunders. Groups overlap. This is not a new independent test."}
    for name,path in paths:
        ck=torch.load(path,map_location=DEVICE,weights_only=True)
        if ck["info"].get("split_fingerprint")!=manifest:
            raise RuntimeError("Incompatible checkpoint split")
        eng.model.load_state_dict(ck["model_state_dict"])
        metrics=score(eng.model,enc,val,items)
        report["models"][name]=metrics
        print(name)
        for group,c in sorted(metrics.items()):
            print(f"  {group}: top1={c['top1']/c['n']:.1%} top3={c['top3']/c['n']:.1%} n={c['n']}")
    Path("tal-v22-motif-audit.json").write_text(json.dumps(report,indent=2))
if __name__=="__main__":
    main()
