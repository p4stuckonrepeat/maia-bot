"""Offline Tal sacrifice fidelity benchmark. Never trains or changes a checkpoint."""
import argparse
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import threading
import zipfile

import chess
import chess.engine
import chess.pgn

ROOT = Path(__file__).resolve().parent
PANEL = ROOT / "tal/fidelity-100.json"
ARCHIVE = "4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd"
BASE = "3fc6181d5db789b45a15305732148757ae74efa3e0028e81ba335b462dac45c2"
VALUES = (0, 100, 300, 300, 500, 900, 0)
LOCAL = threading.local()
ENGINES = []


def sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def material(b, side):
    return sum(VALUES[k]*(len(b.pieces(k, side))-len(b.pieces(k, not side)))
               for k in range(1,6))


def loss(b, line):
    """Minimum net material given up after their capture and our continuation."""
    if len(line) < 3:
        return 0
    side = b.turn
    start = material(b, side)
    c = b.copy(stack=False)
    c.push(line[0])
    if not c.is_capture(line[1]):
        return 0
    c.push(line[1])
    lost = start - material(c, side)
    c.push(line[2])
    return max(0, min(lost, start-material(c, side)))


def candidates(path):
    if sha(path) != ARCHIVE:
        raise ValueError("Archive differs from the original benchmark")
    with zipfile.ZipFile(path) as z:
        pgn = io.StringIO("\n".join(z.read(n).decode("latin-1") for n in z.namelist()
                                   if n.lower().endswith(".pgn")))
    games = []
    while (g := chess.pgn.read_game(pgn)) is not None:
        h = g.headers
        w, b = [bool(re.match(r"^Tal\b",h[k])) for k in ("White","Black")]
        moves = list(g.mainline_moves())
        if w == b or h.get("Variant") or h.get("SetUp") == "1" or len(moves)<10:
            continue
        games.append((w, moves, {k:h.get(k) for k in ("Date","White","Black","Event","Round")}))
    random.Random(1).shuffle(games)
    split = max(50,len(games)//10)
    train_moves = sum((len(m)+int(w))//2 for w,m,_ in games[split:])
    print("games, validation games, train moves",len(games),split,train_moves,flush=True)
    if (len(games),train_moves) != (2430,78346):
        raise ValueError("Training split mismatch")
    pools = [[],[]]
    train_keys = set()
    for i,(side,moves,headers) in enumerate(games):
        b = chess.Board()
        for ply,move in enumerate(moves):
            if b.turn == side:
                key = " ".join(b.fen().split()[:4])
                if i>=split:
                    train_keys.add(key)
                if ply+2 < len(moves) and loss(b,moves[ply:ply+3]) >= 100:
                    pools[int(i>=split)].append((key,dict(game=i,headers=headers,
                        split="validation" if i<split else "train",fen=b.fen(),
                        history=" ".join(m.uci() for m in moves[:ply]),
                        played=[m.uci() for m in moves[ply:ply+3]],
                        material_cp=loss(b,moves[ply:ply+3]))))
            b.push(move)
    rng = random.Random(3301)
    seen = set()
    for pool in pools:
        rng.shuffle(pool)
        for key,row in pool:
            if key in seen or (row["split"]=="validation" and key in train_keys):
                continue
            seen.add(key)
            yield row


def engine():
    if not hasattr(LOCAL, "sf"):
        sf = chess.engine.SimpleEngine.popen_uci(os.getenv("STOCKFISH","/usr/games/stockfish"))
        sf.configure({"Threads":1,"Hash":16,"UCI_LimitStrength":False})
        LOCAL.sf = sf
        ENGINES.append(sf)
    return LOCAL.sf


def search(board, move=None):
    info = engine().analyse(board, chess.engine.Limit(depth=14), game=object(),
                            root_moves=[move] if move else None)
    if info["depth"] < 14:
        raise RuntimeError("Search stopped early")
    return info["score"].pov(board.turn).score(),info["pv"]


def validate(row):
    b = chess.Board(row["fen"])
    move = b.parse_uci(row["played"][0])
    best, pv = search(b)
    if best is None or best < 10 or pv[0]==move:
        return None
    cp, line = search(b,move)
    if cp is None or cp < -30 or best-cp < 40:
        return None
    return dict(row, best=pv[0].uci(),best_cp=best,tal_cp=cp,delta_cp=best-cp,
                tal_pv=[m.uci() for m in line[:3]])


def mine(path, workers):
    rows = list(candidates(path))
    print("material candidates",len(rows),flush=True)
    selected, games = [],set()
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        for i in range(0,len(rows),64):
            for r in pool.map(validate,rows[i:i+64]):
                if r and r["game"] not in games:
                    selected.append(r)
                    games.add(r["game"])
                    if len(selected)==100:
                        return selected
            print("screened",i+64,"accepted",len(selected),flush=True)
    raise RuntimeError(f"Only {len(selected)} qualified")


def close():
    for sf in ENGINES:
        sf.quit()


def predict(path, rows):
    import torch
    from maia3.uci import MAIA3Model, Maia3UCIEngine, parse_args, get_legal_moves_mask
    cfg = parse_args(["--model","maia3-79m","--checkpoint",str(path),
                      "--use-uci-history","--device","cpu"])
    e = Maia3UCIEngine(cfg)
    model = MAIA3Model(cfg)
    ck = torch.load(path, map_location="cpu", weights_only=True)
    state = ck.get("model_state_dict",ck)
    model.load_state_dict({k.replace("smolgen","gab"):v for k,v in state.items()}, strict=True)
    model.eval()
    del ck,state
    moves = []
    with torch.inference_mode():
        for start in range(0,len(rows),8):
            tokens, masks, boards = [],[],[]
            for r in rows[start:start+8]:
                e.cmd_position("position startpos moves "+r["history"])
                assert e.board.fen()==r["fen"]
                boards.append(e.board)
                tokens.append(e._tokens_from_history(e.history))
                masks.append(get_legal_moves_mask(e.board, e.all_moves_dict))
            elo = torch.full((len(tokens),),2600.,dtype=torch.float32)
            logits = model(torch.stack(tokens),elo,elo)[0]
            mask = torch.stack(masks)
            assert torch.isfinite(logits[mask]).all()
            ids = logits.masked_fill(~mask,float("-inf")).argmax(-1)
            for board,idx in zip(boards,ids.tolist()):
                e.board = board
                moves.append(e._move_from_index(idx).uci())
    return moves


def alternative(item):
    fen,uci = item
    board = chess.Board(fen)
    cp, pv = search(board, board.parse_uci(uci))
    given = loss(board,pv)
    return dict(cp=cp,material_cp=given,pv=[m.uci() for m in pv[:3]],
                different_sacrifice=given>=100 and cp is not None and cp>=-30)


def stats(results):
    n = len(results)
    out = {"n":n}
    for model in ("tal","base"):
        exact = sum(r[model]["exact"] for r in results)
        other = sum(r[model]["different_sacrifice"] for r in results)
        out[model] = dict(exact=exact,other=other,either=exact+other)
    for k in ("exact","other","either"):
        out[k+"_delta_pp"] = round(100*(out["tal"][k]-out["base"][k])/n,2)
    for k in ("exact","either"):
        def hit(row, name):
            return int(row[name]["exact"] or (k=="either" and row[name]["different_sacrifice"]))
        diffs = [hit(r,"tal")-hit(r,"base") for r in results]
        rng = random.Random(147)
        samples = sorted(sum(rng.choices(diffs,k=n)) for _ in range(10000))
        out[k+"_paired_bootstrap95_pp"] = [round(100*samples[i]/n,2) for i in (249,9749)]
    return out


def evaluate(rows, args):
    import torch
    torch.set_num_threads(3)
    if sha(args.base)!=BASE:
        raise ValueError("Expected the pinned upstream 79M reference")
    if len(rows)!=100 or len({r["fen"] for r in rows})!=100 or len({r["game"] for r in rows})!=100:
        raise ValueError("Panel requires 100 different games and positions")
    for r in rows:
        b = chess.Board(r["fen"])
        check = b.copy()
        for uci in r["played"]:
            check.push_uci(uci)
        assert r["tal_pv"][0] == r["played"][0]
        assert loss(b,[chess.Move.from_uci(m) for m in r["played"]])==r["material_cp"]>=100
        assert r["best_cp"]-r["tal_cp"]==r["delta_cp"]>=40 and r["tal_cp"]>=-30
    preds = {k:predict(path,rows) for k,path in [("tal",args.checkpoint),("base",args.base)]}
    todo = sorted({(r["fen"],m) for moves in preds.values() for r,m in zip(rows,moves)
                   if r["played"][0]!=m})
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        labels = dict(zip(todo,pool.map(alternative,todo)))
    results = []
    for i,r in enumerate(rows):
        ref = r["played"][0]
        record = dict(game=r["game"],split=r["split"],actual=ref)
        for k,moves in preds.items():
            move = moves[i]
            details = ({"different_sacrifice":False} if move==ref else labels[r["fen"],move])
            record[k] = dict(move=move,exact=move==ref,**details)
        results.append(record)
    summary = {"all":stats(results)}
    confirmed = [result for r,result in zip(rows,results)
                 if loss(chess.Board(r["fen"]),[chess.Move.from_uci(m) for m in r["tal_pv"]])>=100]
    if confirmed:
        summary["also_in_engine_line"] = stats(confirmed)
    for split in ("validation","train"):
        sample = [r for r in results if r["split"]==split]
        if sample:
            summary[split] = stats(sample)
    return dict(summary=summary,stockfish=ENGINES[-1].id["name"] if ENGINES else None,
                depth=14,panel_sha256=sha(args.panel),base_sha256=BASE,
                checkpoint_sha256=sha(args.checkpoint),torch=str(torch.__version__),
                chess=chess.__version__,predictions=results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--checkpoint",type=Path,required=True)
    cli.add_argument("--base",type=Path,required=True)
    cli.add_argument("--panel",type=Path,default=PANEL)
    cli.add_argument("--mine",type=Path,metavar="Tal.zip",help="Rebuild the panel before comparison")
    cli.add_argument("--workers",type=int,default=2)
    cli.add_argument("--out",type=Path,default=Path("fidelity-result.json"))
    args = cli.parse_args()
    try:
        if args.mine:
            data = mine(args.mine,args.workers)
            args.panel.write_text(json.dumps(data,indent=2)+"\n")
        report = evaluate(json.loads(args.panel.read_text()),args)
        print(json.dumps(report["summary"],indent=2))
        args.out.write_text(json.dumps(report,indent=2)+"\n")
    finally:
        close()
