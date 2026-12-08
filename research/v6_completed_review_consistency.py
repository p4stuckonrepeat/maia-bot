"""Historical completed-game review consistency audit.

This module is a batch-only experiment on a pinned Tal archive. It does
not expose an API, accept arbitrary positions, or change a playing bot.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import random
import sys
import zipfile

ARCHIVE_SHA = "4fef900575a39450bfe953fd60ede363c2d72994fdf388494374d68708588afd"
SOURCE_COMMIT = "1d2beee7b55f80cdc1573fa2c3d5fbf7305a50d0"
SEED = 620851
CFG = {"elo":2800,"oppo_elo":2600,"temperature":.85,"top_p":.9}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def stable_primary(rows):
    """Primary choice for completed-game reports; alternatives stay separate."""
    if not rows or any(not math.isfinite(w) or w <= 0 for _,w in rows):
        raise ValueError("invalid review weights")
    if len({u for u,_ in rows}) != len(rows):
        raise ValueError("duplicate candidate")
    return min(rows,key=lambda x:(-x[1],x[0]))[0]


def identity(board):
    return (board.root().fen(), tuple(m.uci() for m in board.move_stack), board.fen())


def source_games(path, limit=4):
    import chess.pgn
    if digest(path) != ARCHIVE_SHA:
        raise ValueError("unapproved historical archive digest")
    games=[]
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".pgn"):
                continue
            if info.file_size>50_000_000:
                raise ValueError("oversized PGN")
            with io.StringIO(z.read(info).decode("latin-1")) as f:
                while g:=chess.pgn.read_game(f):
                    if g.errors or g.headers["Result"] not in ("1-0","0-1","1/2-1/2"):
                        continue
                    names=[g.headers[k].split(",")[0].strip().lower() for k in ("White","Black")]
                    if names.count("tal")!=1:
                        continue
                    moves=list(g.mainline_moves())
                    if len(moves)<48:
                        continue
                    games.append((g,names[0]=="tal"))
                    if len(games)==limit:
                        return games
    raise ValueError("insufficient fixed historical games")


def score_board(model,board,book):
    from bot.book import key
    from bot.style import classical_score,tal_plan_score
    legal={m.uci():m for m in board.legal_moves}
    recorded=[(u,float(n)) for u,n in book["white" if board.turn else "black"].get(key(board),{}).items() if u in legal and n>0]
    if recorded:
        return sorted(recorded),"BOOK"
    before=identity(board)
    _,top,_=model.choose(board,CFG,candidates=8)
    rows=[]
    for c in top:
        m=c["move"]
        if m.uci() not in legal:
            raise ValueError("illegal native candidate")
        p=float(c["policy"])+1e-9
        if not math.isfinite(p) or p<=0:
            raise ValueError("invalid native probability")
        try:
            st=classical_score(board,m)
        except Exception:
            st=0.
        try:
            plan=tal_plan_score(board,m)
        except Exception:
            plan=0.
        w=p*math.exp(1.2*(st+1.4*.35*plan))
        rows.append((m.uci(),w))
    if identity(board)!=before:
        raise ValueError("scoring mutated board or history")
    return sorted(rows),"MODEL"


def historical_review(model, games, book):
    import chess
    result=[]
    rng=random.Random(SEED)
    for gi,(game,side) in enumerate(games):
        moves=list(game.mainline_moves())
        b=game.board()
        selected=[]
        for i,m in enumerate(moves):
            if b.turn==side and 24<=i<=72 and len(selected)<8 and b.legal_moves.count()>1:
                selected.append(i)
            b.push(m)
        if not selected:
            raise ValueError("no eligible review positions")
        observations={i:[] for i in selected}
        # Different traversal orders, each built via actual undo/redo on a
        # single board. No cached inference is used to hide nondeterminism.
        orders=[selected,selected[::-1],rng.sample(selected,len(selected))]
        for order in orders:
            b=game.board()
            for ply in order:
                while len(b.move_stack)>ply:
                    b.pop()
                while len(b.move_stack)<ply:
                    b.push(moves[len(b.move_stack)])
                expected=game.board()
                for m in moves[:ply]:
                    expected.push(m)
                if identity(b)!=identity(expected):
                    raise ValueError("navigation reconstruction mismatch")
                rows,source=score_board(model,b,book)
                if not rows:
                    raise ValueError("missing review candidates")
                observations[ply].append((rows,source,stable_primary(rows)))
        for ply,obs in observations.items():
            first,source,pick=obs[0]
            drifts=[]
            for rows,s,p in obs[1:]:
                if s!=source or set(dict(rows))!=set(dict(first)):
                    drifts.append(None)
                else:
                    a=dict(first);z=dict(rows)
                    drifts.append(max(abs(a[u]/sum(a.values())-z[u]/sum(z.values())) for u in a))
            old_draws=[pick] if source=="BOOK" else rng.choices([u for u,_ in first],weights=[w for _,w in first],k=32)
            result.append(dict(game=gi,ply=ply,source=source,actual=moves[ply].uci(),
                stable_picks=[x[2] for x in obs],old_sampled_distinct=len(set(old_draws)),
                maximum_probability_drift=None if any(x is None for x in drifts) else max(drifts),
                consistent=all(x[2]==pick for x in obs)))
    return result


def smoke():
    assert stable_primary([("b",.2),("a",.2)])=="a"
    assert stable_primary([("a",.2),("b",.8)])=="b"
    assert stable_primary([("b",.8),("a",.2)])=="b"
    import chess
    a=chess.Board()
    for u in ("g1f3","g8f6","f3g1","f6g8"):
        a.push_uci(u)
    b=chess.Board(a.fen())
    assert a.fen()==b.fen() and identity(a)!=identity(b)
    expected=identity(a)
    m=a.pop();a.push(m)
    assert identity(a)==expected
    print("synthetic tie, ordering, and history controls passed")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--smoke",action="store_true")
    for n in ("archive","checkpoint","legacy","output"):
        p.add_argument("--"+n,type=Path)
    a=p.parse_args()
    if a.smoke:
        smoke()
        return
    if any(getattr(a,n) is None for n in ("archive","checkpoint","legacy","output")):
        p.error("archive, checkpoint, legacy and output are required")
    # Verify the checked-out source, not a mutable branch name.
    import subprocess
    head=subprocess.check_output(["git","-C",str(a.legacy),"rev-parse","HEAD"],text=True).strip()
    if head!=SOURCE_COMMIT:
        raise ValueError("wrong v6 source commit")
    games=source_games(a.archive)
    sys.path.insert(0,str(a.legacy.resolve()))
    import torch
    from bot.engine import Maia
    torch.set_num_threads(2)
    torch.manual_seed(SEED)
    model=Maia("maia3-79m",str(a.checkpoint.resolve()))
    book=json.loads((a.legacy/"book-tal.json").read_text())
    rows=historical_review(model,games,book)
    model_rows=[r for r in rows if r["source"]=="MODEL"]
    report=dict(source_commit=head,checkpoint_sha256=digest(a.checkpoint),
        archive_sha256=digest(a.archive),games=len(games),positions=len(rows),
        non_book_positions=len(model_rows),repeat_evaluations=len(rows)*3,
        inconsistent_primary=sum(not r["consistent"] for r in rows),
        simulated_old_sampling_variable=sum(r["old_sampled_distinct"]>1 for r in model_rows),
        probability_drift_failures=sum(r["maximum_probability_drift"] is None or r["maximum_probability_drift"]>2e-6 for r in rows),
        historical_matches=sum(r["stable_picks"][0]==r["actual"] for r in rows),
        rows=rows,limitations=["Fixed completed historical games only.",
          "Old sampling variation is simulated from the observed legacy weights, not a live-service reproduction.",
          "Stable primary choice is not proof of tactical strength or a reduction in genuine blunders.",
          "No deployment, model weights, or serving routes changed."])
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},indent=2),flush=True)
    if not model_rows or report["inconsistent_primary"] or report["probability_drift_failures"]:
        raise SystemExit("consistency acceptance failed")


if __name__=="__main__":
    main()
