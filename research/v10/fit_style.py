"""Fit a bounded residual on original train games; validation is development only.

No original test decisions are evaluated. Opening-prefix and exact-position
overlaps with fitted positions are excluded from development validation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import zipfile

import chess
import chess.pgn
import numpy as np
from scipy.optimize import minimize

from tal.protocol import partition, game_id
from tal.v10_style import FEATURES, features, phase


SOURCE = "https://www.pgnmentor.com/players/Tal.zip"


def archive(path):
    raw = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        text = "\n".join(z.read(n).decode("latin-1") for n in z.namelist() if n.lower().endswith(".pgn"))
    games, skipped = [], Counter()
    stream = io.StringIO(text)
    while (g := chess.pgn.read_game(stream)) is not None:
        sides = [c for c, name in ((True, "White"), (False, "Black"))
                 if g.headers.get(name, "").split(",")[0].strip().lower() == "tal"]
        if (len(sides) != 1 or g.errors or g.headers.get("Result") not in ("1-0", "0-1", "1/2-1/2")
                or g.board().fen() != chess.STARTING_FEN or g.headers.get("Variant")):
            skipped["unsupported_or_uncompleted"] += 1
            continue
        b = g.board()
        moves = list(g.mainline_moves())
        valid = True
        for move in moves:
            if b.is_game_over(claim_draw=False) or move not in b.legal_moves:
                valid = False
                break
            b.push(move)
        end = b.outcome(claim_draw=False)
        if not valid or (end and end.result() != g.headers["Result"]):
            skipped["invalid_history_or_result"] += 1
            continue
        games.append({"moves": [m.uci() for m in moves], "tal": sides[0],
                      "result": g.headers["Result"], "year": g.headers.get("Date", "?")[:4]})
    return partition(games), dict(skipped), hashlib.sha256(raw).hexdigest()


def positions(games, cap, forbidden_prefixes=(), forbidden_fens=()):
    rows = []
    for game in sorted(games, key=lambda g: hashlib.sha256(("tal10:"+game_id(g)).encode()).hexdigest()):
        if tuple(game["moves"][:24]) in forbidden_prefixes:
            continue
        board = chess.Board()
        eligible = []
        for ply, u in enumerate(game["moves"]):
            if (24 <= ply < 120 and board.turn == game["tal"] and
                    not board.is_game_over(claim_draw=True) and
                    " ".join(board.fen().split()[:4]) not in forbidden_fens):
                eligible.append((board.copy(stack=True), u, game_id(game)))
            board.push_uci(u)
        # Six positions spread through each game, not selected by motifs or result.
        if eligible:
            rows.extend(eligible[i*len(eligible)//min(6, len(eligible))]
                        for i in range(min(6, len(eligible))))
        if len(rows) >= cap:
            break
    return rows[:cap]


def cache(rows, ref, destination):
    from chessds_dsc.predictor import PositionInput
    from research.v6_independent.long_horizon import legal_distribution
    out = []
    for i in range(0, len(rows), 8):
        batch = rows[i:i+8]
        preds = ref.net.predict_batch([PositionInput(b) for b, _, _ in batch])
        for (board, actual, gid), pred in zip(batch, preds, strict=True):
            p = legal_distribution(board, pred)
            moves = sorted(p)
            out.append({"history": [m.uci() for m in board.move_stack], "fen": board.fen(),
                        "game": gid, "phase": phase(board), "moves": moves,
                        "probabilities": [p[u] for u in moves], "target": moves.index(actual),
                        "features": [features(board, chess.Move.from_uci(u)) for u in moves]})
        if i % 80 == 0:
            print(f"cached {min(i+8, len(rows))}/{len(rows)}", flush=True)
    destination.write_text(json.dumps(out, separators=(",", ":")))
    return out


def prepare(rows):
    sizes = [len(r["moves"]) for r in rows]
    starts = np.cumsum([0]+sizes[:-1])
    x = np.concatenate([r["features"] for r in rows]).astype(np.float64)
    logp = np.log(np.maximum(1e-12, np.concatenate([r["probabilities"] for r in rows])))
    targets = starts+np.array([r["target"] for r in rows])
    groups = np.repeat(np.arange(len(rows)), sizes)
    return x, logp, targets, starts, groups


def softmax(z, starts, groups):
    maximum = np.maximum.reduceat(z, starts)
    e = np.exp(z-maximum[groups])
    total = np.add.reduceat(e, starts)
    return e/total[groups], maximum+np.log(total)


def metrics(rows, w, strength):
    x, logp, targets, starts, groups = prepare(rows)
    z = logp+np.clip(strength*(x@w), -.35, .35)
    p, logz = softmax(z, starts, groups)
    ends = np.append(starts[1:], len(z))
    hits = np.array([a+int(np.argmax(z[a:b])) == t for a, b, t in zip(starts, ends, targets, strict=True)])
    return {"positions": len(rows), "games": len({r["game"] for r in rows}),
            "exact_matches": int(hits.sum()), "top1": float(hits.mean()),
            "nll": float(np.mean(logz-z[targets])),
            "by_phase": {ph: {"positions": int(mask.sum()), "top1": float(hits[mask].mean())}
                         for ph in ("middle", "ending")
                         if (mask := np.array([r["phase"] == ph for r in rows])).any()}}


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--archive", type=Path, required=True)
    a.add_argument("--checkpoint", type=Path, required=True)
    a.add_argument("--cache", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--train-positions", type=int, default=1200)
    a.add_argument("--validation-positions", type=int, default=300)
    args = a.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    if not (args.cache/"train.json").exists():
        (train, validation, _unused_test), skipped, sha = archive(args.archive)
        fitted = positions(train, args.train_positions)
        prefixes = {tuple(g["moves"][:24]) for g in train}
        fens = {" ".join(b.fen().split()[:4]) for b, _, _ in fitted}
        valid = positions(validation, args.validation_positions, prefixes, fens)
        if len(valid) < 100:
            raise ValueError("insufficient prefix-disjoint development validation positions")
        meta = {"archive_sha256": sha, "source": SOURCE, "skipped": skipped,
                "train_games_in_archive": len(train), "development_validation_games_in_archive": len(validation),
                "train_positions_requested": args.train_positions,
                "development_validation_positions_requested": args.validation_positions}
        (args.cache/"metadata.json").write_text(json.dumps(meta, indent=2))
        from research.v6_independent.foundation_loader import load
        ref = load(args.checkpoint, "dsc-150m", threads=2)
        cache(fitted, ref, args.cache/"train.json")
        cache(valid, ref, args.cache/"validation.json")
    train = json.loads((args.cache/"train.json").read_text())
    validation = json.loads((args.cache/"validation.json").read_text())
    if {r["game"] for r in train} & {r["game"] for r in validation}:
        raise ValueError("game leakage")
    x, logp, targets, starts, groups = prepare(train)
    ridge = .05
    def objective(w):
        p, logz = softmax(logp+x@w, starts, groups)
        loss = np.mean(logz-(logp+x@w)[targets])+.5*ridge*(w@w)
        grad = (x.T@p-x[targets].sum(0))/len(targets)+ridge*w
        return loss, grad
    result = minimize(objective, np.zeros(len(FEATURES)), jac=True, method="L-BFGS-B",
                      options={"maxiter": 150, "ftol": 1e-10})
    if not result.success:
        raise RuntimeError(result.message)
    w = result.x
    base = metrics(validation, w, 0.)
    candidates = {str(s): metrics(validation, w, s) for s in (.25, .5, 1.)}
    # Predeclared development gate. These are development results, not a
    # fresh independent holdout or proof of historical identity/strength.
    eligible = [s for s in (.25, .5, 1.) if candidates[str(s)]["nll"] <= base["nll"]-.005
                and candidates[str(s)]["exact_matches"] >= base["exact_matches"]
                and all(candidates[str(s)]["by_phase"][ph]["top1"] >= row["top1"]
                        for ph, row in base["by_phase"].items())]
    selected = min(eligible, key=lambda s: candidates[str(s)]["nll"]) if eligible else 0.
    report = {**json.loads((args.cache/"metadata.json").read_text()), "features": list(FEATURES),
              "weights": w.tolist(), "enabled": selected > 0, "strength": selected,
              "logit_delta_cap": .35, "ridge": ridge,
              "train": metrics(train, w, selected), "validation_baseline": base,
              "validation_candidates": candidates,
              "limits": ["Previously used original validation is development data, not a fresh test.",
                         "Original test positions were not evaluated. Upstream neural pretraining overlap is unknown.",
                         "Residual fits post-opening choices, with no opening weights or future continuation features.",
                         "Native-policy residual metrics do not establish improvement over v7.2 search or human Elo.",
                         "No detector access or detector evasion measurement."]}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps({k: report[k] for k in ("enabled", "strength", "train", "validation_baseline", "validation_candidates")}, indent=2))


if __name__ == "__main__":
    main()
