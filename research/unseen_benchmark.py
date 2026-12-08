"""Offline benchmark for completed PGNs. No network service or live-game integration."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import chess
import chess.pgn
import chess.engine

RESULTS = {"1-0", "0-1", "1/2-1/2"}

def read_games(path):
    with open(path, encoding="utf-8-sig", errors="strict") as f:
        while (g := chess.pgn.read_game(f)) is not None:
            if g.errors or g.headers.get("Result") not in RESULTS:
                raise ValueError(f"{path}: malformed or unfinished PGN")
            b = g.board()
            moves = tuple(g.mainline_moves())
            if not moves or b.fen() != chess.Board().fen():
                raise ValueError(f"{path}: empty or nonstandard initial position")
            for m in moves:
                if m not in b.legal_moves:
                    raise ValueError(f"{path}: illegal move")
                b.push(m)
            result = b.outcome(claim_draw=False)
            if result and result.result() != g.headers["Result"]:
                raise ValueError(f"{path}: inconsistent result")
            yield g

def key(g):
    return tuple(m.uci() for m in g.mainline_moves())

def fingerprint(keys):
    return hashlib.sha256(json.dumps(sorted(keys), separators=(",", ":")).encode()).hexdigest()

def distinct(games):
    seen = set()
    for g in games:
        k = key(g)
        if k not in seen:
            seen.add(k)
            yield g

def overlap(a, b):
    # Reject exact duplicates and truncated copies; ordinary shared openings
    # are not considered duplicate games.
    by_prefix = {}
    for k in a:
        by_prefix.setdefault(k[:min(16, len(k))], []).append(k)
    for k in b:
        for n in range(1, min(16, len(k))+1):
            for other in by_prefix.get(k[:n], []):
                if k[:min(len(k), len(other))] == other[:min(len(k), len(other))]:
                    return True
        # A shorter evaluation record may be a prefix of a reference game.
        if len(k)<16 and any(x[:len(k)]==k for x in a):
            return True
    return False

def split_games(games):
    games = sorted(distinct(games), key=lambda g: hashlib.sha256(" ".join(key(g)).encode()).hexdigest())
    n = len(games)
    if n < 20:
        raise ValueError("Need at least 20 distinct games for a development split")
    return games[:int(n*.8)], games[int(n*.8):int(n*.9)], games[int(n*.9):]

def phase(b):
    if b.fullmove_number <= 15:
        return "opening"
    nonpawns = sum(len(b.pieces(p,c)) for c in chess.COLORS for p in (chess.KNIGHT,chess.BISHOP,chess.ROOK,chess.QUEEN))
    return "endgame" if nonpawns <= 6 else "middlegame"

def side_for(g, player):
    if not player:
        return None
    hits = [c for c, name in [(chess.WHITE,g.headers.get("White","")),(chess.BLACK,g.headers.get("Black",""))] if player.casefold() in name.casefold()]
    if len(hits)!=1:
        raise ValueError(f"Expected exactly one matching player in {g.headers}")
    return hits[0]

def ranked(policy, board, prediction=None):
    moves = (prediction if prediction is not None else policy.model.predict(board)).moves
    legal = {m.uci() for m in board.legal_moves}
    if not moves or not set(moves) <= legal:
        raise ValueError("invalid policy output")
    if any(not math.isfinite(float(p)) or float(p)<0 for p in moves.values()):
        raise ValueError("expected finite nonnegative policy probabilities")
    total = sum(float(p) for p in moves.values())
    if total<=0:
        raise ValueError("empty policy mass")
    return sorted(moves, key=lambda u:(-moves[u],u)), {u:float(p)/total for u,p in moves.items()}

def summary(rows):
    if not rows:
        return {"positions":0}
    out = {"positions":len(rows)}
    for k in ("top1","top3","nll","confidence","brier","actual_cp_loss","policy_cp_loss","wdl_nll","wdl_brier","expected_score_error"):
        vals = [r[k] for r in rows if k in r]
        if vals:
            out[k] = statistics.mean(vals)
    return out

def sequences(rows, length):
    groups = {}
    for r in rows:
        groups.setdefault((r["game"],r["side"]),[]).append(r)
    count = hits = 0
    for group in groups.values():
        for i in range(len(group)-length+1):
            w = group[i:i+length]
            if any(r["phase"]=="opening" for r in w) or any(b["ply"]!=a["ply"]+2 for a,b in zip(w,w[1:])):
                continue
            count+=1
            hits+=int(all(r["top1"] for r in w))
    return {"matches":hits,"windows":count,"rate":hits/count if count else None}

def bootstrap(rows, seed=83, reps=1000):
    groups = {}
    for r in rows:
        groups.setdefault(r["game"],[]).append(r["top1"])
    groups = list(groups.values())
    if not groups:
        return None
    sums=[(sum(g),len(g)) for g in groups]
    rng=random.Random(seed)
    estimates=[]
    for _ in range(reps):
        sample=rng.choices(sums,k=len(sums))
        estimates.append(sum(x[0] for x in sample)/sum(x[1] for x in sample))
    estimates.sort()
    return [estimates[int(.025*reps)],estimates[int(.975*reps)]]

def cp_loss(engine, board, moves, nodes):
    limit=chess.engine.Limit(nodes=nodes)
    best=engine.analyse(board,limit)["score"].pov(board.turn).score(mate_score=10000)
    out={}
    for u in set(moves):
        score=engine.analyse(board,limit,root_moves=[chess.Move.from_uci(u)])["score"].pov(board.turn).score(mate_score=10000)
        out[u]=max(0,best-score)
    return out

def evaluate(games, policy, player=None, engine=None, nodes=10000):
    rows=[]
    for gi,g in enumerate(games):
        b=g.board()
        target=side_for(g,player)
        for ply,m in enumerate(g.mainline_moves()):
            if target is None or b.turn==target:
                prediction=policy.model.predict(b)
                order, probs=ranked(policy,b,prediction)
                u=m.uci()
                p=probs.get(u,0.)
                r={"game":gi,"side":int(b.turn),"ply":ply,"phase":phase(b),"top1":int(order[0]==u),"top3":int(u in order[:3]),"nll":-math.log(max(p,1e-12)),"confidence":probs[order[0]],"brier":sum(x*x for x in probs.values())-2*p+1}
                result=g.headers["Result"]
                outcome=1 if result=="1/2-1/2" else (0 if (result=="1-0")==bool(b.turn) else 2)
                wdl=[float(prediction.wdl.win),float(prediction.wdl.draw),float(prediction.wdl.loss)]
                if any(not math.isfinite(x) or x<0 for x in wdl) or abs(sum(wdl)-1)>1e-4:
                    raise ValueError("invalid WDL prediction")
                r.update(wdl_nll=-math.log(max(wdl[outcome],1e-12)),
                         wdl_brier=sum((x-int(i==outcome))**2 for i,x in enumerate(wdl)),
                         expected_score_error=abs(wdl[0]+.5*wdl[1]-(1-.5*outcome)))
                if engine:
                    loss=cp_loss(engine,b,[u,order[0]],nodes)
                    r.update(actual_cp_loss=loss[u],policy_cp_loss=loss[order[0]])
                rows.append(r)
            b.push(m)
    return {"overall":summary(rows),"game_cluster_top1_95ci":bootstrap(rows),"phases":{p:summary([r for r in rows if r["phase"]==p]) for p in ("opening","middlegame","endgame")},"post_opening_three":sequences(rows,3),"post_opening_five":sequences(rows,5)}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--assets",type=Path,required=True)
    p.add_argument("--evaluation-pgn",type=Path,required=True)
    p.add_argument("--reference-pgn",type=Path,action="append",required=True)
    p.add_argument("--player",help="Optional player name substring; omit to evaluate both sides")
    p.add_argument("--stockfish",help="Optional path to local UCI engine")
    p.add_argument("--nodes",type=int,default=10000)
    p.add_argument("--threads",type=int,default=2)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.nodes<=0:
        p.error("nodes must be positive")
    games=list(distinct(read_games(a.evaluation_pgn)))
    reference={key(g) for path in a.reference_pgn for g in read_games(path)}
    if not games or not reference:
        raise ValueError("evaluation and reference corpora must be nonempty")
    if overlap(reference,[key(g) for g in games]):
        raise ValueError("evaluation games overlap reference corpus")
    from server import FrozenPolicy
    policy=FrozenPolicy(a.assets,a.threads)
    engine=chess.engine.SimpleEngine.popen_uci(a.stockfish) if a.stockfish else None
    try:
        if engine:
            engine.configure({"Threads":1,"Hash":64})
        report=evaluate(games,policy,a.player,engine,a.nodes)
    finally:
        if engine:
            engine.quit()
    report.update(model="unmodified DSC-150M v1",games=len(games),reference_games=len(reference),evaluation_fingerprint=fingerprint([key(g) for g in games]),reference_fingerprint=fingerprint(reference),stockfish_nodes=a.nodes if engine else None,notes=["Completed games only; PGN result headers are declarative, not independent proof of provenance.","No overlap with supplied reference archive; foundation pretraining overlap remains unknown.","Historical sequence scores are teacher-forced, not autonomous play. Engine CP loss is an approximate fixed-node proxy, not a proof of objective quality. WDL metrics compare predicted outcomes with observed game results, not objective position values."])
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,indent=2,allow_nan=False))
if __name__=="__main__":
    main()
