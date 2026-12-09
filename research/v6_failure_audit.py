"""Offline failure audit: completed scores only, no service or external engine.

Exhaustive short mating certificates are facts. Native WDL changes are only
diagnostic signals, not objective evaluations or training labels.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import math

import chess
import chess.pgn
from research.v6_tactical_cognition import mate_one, read_anchors


def mate_within_two(board):
    """Find an exact witness: mate now or mate after every legal defense.
    Includes quiet threats. A defender's available draw claim refutes the
    forced-mate certificate; an attacker's optional claim does not.
    """
    if board.is_game_over(claim_draw=False):
        return None
    wins = mate_one(board)
    if wins:
        return {"move": wins[0], "replies": {}, "distance": 1}
    candidates = sorted(board.legal_moves,
                        key=lambda m: (not board.gives_check(m), m.uci()))
    b = board.copy(stack=True)
    for move in candidates:
        b.push(move)
        try:
            if b.is_game_over(claim_draw=True):
                continue
            proof = {}
            replies = list(b.legal_moves)
            for reply in replies:
                b.push(reply)
                try:
                    answers = [] if b.is_game_over(claim_draw=False) else mate_one(b)
                    if not answers:
                        break
                    proof[reply.uci()] = answers[0]
                finally:
                    b.pop()
            if replies and len(proof) == len(replies):
                return {"move": move.uci(), "replies": proof, "distance": 2}
        finally:
            b.pop()
    return None


def after(board, uci):
    child = board.copy(stack=True)
    child.push_uci(uci)
    return child


def verify_certificate(board, cert):
    b = after(board, cert["move"])
    if cert["distance"] == 1:
        assert b.is_checkmate() and not cert["replies"]
        return
    assert cert["distance"] == 2 and not b.is_game_over(claim_draw=True)
    assert set(cert["replies"]) == {m.uci() for m in b.legal_moves}
    for reply, answer in cert["replies"].items():
        assert after(after(b, reply), answer).is_checkmate()


def completed_losses(path, cap):
    """Revalidate previously published v6_internal completed losses.
    Audit rather than reuse these benchmark games as training data.
    """
    selected = []
    with path.open() as f:
        while g := chess.pgn.read_game(f):
            names = [g.headers.get(k) for k in ("White", "Black")]
            if names.count("Tal research v6_internal") != 1:
                continue
            side = names[0] == "Tal research v6_internal"
            if g.headers.get("Result") != ("0-1" if side else "1-0"):
                continue
            if g.errors:
                raise ValueError("invalid loss PGN")
            b = g.board()
            moves = tuple(g.mainline_moves())
            gid = hashlib.sha256(" ".join(m.uci() for m in moves).encode()).hexdigest()
            rows = []
            for move in moves:
                if b.turn == side and b.ply() >= 24 and b.legal_moves.count() >= 2:
                    rows.append((gid, b.ply(), b.copy(stack=True), move.uci(), ()))
                b.push(move)
            outcome = b.outcome(claim_draw=True)
            if not outcome or outcome.result() != g.headers["Result"]:
                raise ValueError("loss outcome mismatch")
            # Cover the full post-opening trajectory and always include the
            # final eligible decision. Do not select by evaluation result.
            if len(rows) > cap:
                rows = [rows[round(i*(len(rows)-1)/(cap-1))] for i in range(cap)]
            selected.extend(rows)
    if not selected:
        raise ValueError("no verified standalone losses")
    return selected


def wdl_score(pred):
    win, draw, loss = [float(getattr(pred.wdl, k)) for k in ("win","draw","loss")]
    if any(not math.isfinite(x) or x < 0 for x in (win,draw,loss)) or abs(win+draw+loss-1)>1e-4:
        raise ValueError("invalid native WDL")
    return win + .5*draw


def audit(ref, anchors, partition, batch):
    from chessds_dsc import PositionInput
    from research.unseen_benchmark import ranked
    records = []
    for start in range(0,len(anchors),batch):
        mini = anchors[start:start+batch]
        preds = ref.model.predict_batch([PositionInput(x[2]) for x in mini])
        pending = []
        for (gid,ply,b,played,_),pred in zip(mini,preds,strict=True):
            order, probs = ranked(ref,b,pred)
            if set(probs) != {m.uci() for m in b.legal_moves}:
                raise ValueError("native policy/legal mismatch")
            pick = order[0] if partition == "historical" else played
            if partition == "standalone_loss" and pick != order[0]:
                # Do not silently attribute a different decoding policy to v6.
                # Preserve the recorded action for the historical loss audit.
                mismatch = True
            else:
                mismatch = False
            child = after(b,pick)
            proof = mate_within_two(child)
            if proof:
                verify_certificate(child,proof)
            alternatives = []
            if proof:
                choices = list(dict.fromkeys([played]+order[:8]))
                for u in choices:
                    if u == pick:
                        continue
                    alt_child = after(b,u)
                    other = mate_within_two(alt_child)
                    if other:
                        verify_certificate(alt_child,other)
                    alternatives.append({"move":u,"opponent_mate":other})
                    if other is None:
                        break
            compare = played if played != pick else next((u for u in order if u != pick),None)
            if compare is None:
                raise ValueError("expected at least two legal actions")
            row = dict(partition=partition,game=gid,ply=ply,fen=b.fen(),
                       history=[m.uci() for m in b.move_stack],picked=pick,
                       recorded=played,greedy=order[0],greedy_mismatch=mismatch,
                       picked_probability=probs[pick],comparison=compare,
                       comparison_probability=probs[compare],root_wdl=wdl_score(pred),
                       opponent_mate=proof,alternatives=alternatives,
                       escape_demonstrated=any(x["opponent_mate"] is None for x in alternatives))
            pending.append((row,child,after(b,compare)))
        # Native evaluation after each candidate is not an engine score.
        boards = [b for _,a,c in pending for b in (a,c)]
        # Terminal boards have exact outcomes and no policy distribution.
        # Avoid sending a zero-legal-action board into the model.
        nonterminal = [b for b in boards if not b.is_game_over(claim_draw=False)]
        evaluations = iter(ref.model.predict_batch([PositionInput(b) for b in nonterminal])) if nonterminal else iter(())
        scores = []
        for b in boards:
            end = b.outcome(claim_draw=False)
            scores.append((.5 if end.winner is None else float(end.winner != b.turn))
                          if end else 1-wdl_score(next(evaluations)))
        for i,(row,_,_) in enumerate(pending):
            row["picked_child_wdl"] = scores[2*i]
            row["comparison_child_wdl"] = scores[2*i+1]
            row["native_gap"] = row["comparison_child_wdl"]-row["picked_child_wdl"]
            records.append(row)
        print(partition,start+len(mini),len(anchors),flush=True)
    return records


def summary(rows):
    return dict(positions=len(rows),games=len({r["game"] for r in rows}),
                greedy_mismatches=sum(r["greedy_mismatch"] for r in rows),
                mate_refutations=sum(r["opponent_mate"] is not None for r in rows),
                avoidable_within_horizon=sum(r["escape_demonstrated"] for r in rows),
                native_value_disagreements=sum(r["native_gap"]>=.20 for r in rows))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("assets","v6","historical","standalone","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--batch",type=int,default=8)
    a=p.parse_args()
    if a.batch<1 or any("reserve" in c.casefold() for path in (a.historical,a.standalone) for c in path.resolve().parts):
        p.error("positive batch and non-reserve completed scores required")
    from server import FrozenPolicy
    from research.v7_causal_benchmark import load_v6_adapter
    ref=FrozenPolicy(a.assets,2)
    load_v6_adapter(ref,a.v6)
    groups={"historical":read_anchors(a.historical,64,6),
            "standalone_loss":completed_losses(a.standalone,24)}
    a.out.mkdir(parents=True,exist_ok=False)
    report={"scope":"offline failure discovery; not independent validation or training",
            "notes":["Avoidable means a tested alternative escapes the exact two-move horizon only.",
                     "Native WDL disagreement is a model diagnostic, not proof of move quality."],
            "inputs":{k:hashlib.sha256(v.read_bytes()).hexdigest()
                      for k,v in (("historical",a.historical),("standalone",a.standalone),("v6",a.v6))},
            "results":{}}
    for name,anchors in groups.items():
        rows=audit(ref,anchors,name,a.batch)
        (a.out/(name+".jsonl")).write_text("".join(json.dumps(r,allow_nan=False)+"\n" for r in rows))
        report["results"][name]=summary(rows)
    (a.out/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps(report,allow_nan=False),flush=True)


if __name__=="__main__":
    main()
