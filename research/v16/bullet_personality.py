"""Measure a cheap clock-aware residual on held-out modern Bullet players."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path

import chess
import chess.pgn
import torch

from research.v16.rapid_personality import fold
from tal.v11_policy import bullet_emergency_prior


def examples(archive):
    seen = set()
    rows = []
    for path in sorted(archive.glob("*.json")):
        for record in json.loads(path.read_text()):
            game = chess.pgn.read_game(io.StringIO(record["pgn"]))
            if game is None or game.errors:
                continue
            gid = hashlib.sha256(" ".join(m.uci() for m in game.mainline_moves()).encode()).hexdigest()
            if gid in seen:
                continue
            seen.add(gid)
            initial = game.headers.get("TimeControl", "").split("+")[0]
            if not initial.isdecimal():
                continue
            clock = {chess.WHITE: float(initial), chess.BLACK: float(initial)}
            board = game.board()
            selected = []
            for node in game.mainline():
                side = board.turn
                remaining = clock[side]
                player = game.headers.get("White" if side else "Black", "").casefold()
                count = board.legal_moves.count()
                if (player == path.stem.casefold() and remaining is not None
                        and 0 < remaining <= 10 and board.fullmove_number > 8 and count > 1):
                    selected.append((board.copy(), node.move, remaining))
                clock[side] = node.clock()
                board.push(node.move)
            # Even spacing across the low-clock segment avoids one game dominating.
            stride = max(1, math.ceil(len(selected) / 6))
            for board, actual, remaining in selected[::stride]:
                prior = bullet_emergency_prior(board)
                moves = sorted(prior)
                prev = board.peek() if board.move_stack else None
                features = []
                for uci in moves:
                    move = chess.Move.from_uci(uci)
                    piece = board.piece_type_at(move.from_square)
                    features.append([
                        math.log(prior[uci]), remaining / 10, len(moves) / 60,
                        float(board.is_check()), float(board.gives_check(move)),
                        float(board.is_capture(move)), float(bool(prev and move.to_square == prev.to_square)),
                        float(board.is_castling(move)), float(piece == chess.KING),
                        float(piece == chess.PAWN), float(bool(move.promotion)),
                    ])
                meta = {"game": gid, "player": path.stem, "remaining_seconds": remaining}
                rows.append((meta, torch.tensor([math.log(prior[u]) for u in moves]),
                             torch.tensor(features), moves.index(actual.uci())))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    rows = examples(args.archive)
    players = sorted({row[0]["player"] for row in rows})
    if len(players) < 3:
        raise ValueError("A player holdout requires at least three eligible samples")
    folds = []
    for player in players:
        training = [row for row in rows if row[0]["player"] != player]
        holdout = [row for row in rows if row[0]["player"] == player]
        folds.append({"player": player, "games": len({x[0]["game"] for x in holdout}),
                      **fold(training, holdout)})
    delta = sum(f["positions"] * (f["candidate_nll"] - f["baseline_nll"]) for f in folds) / len(rows)
    exact_delta = sum(f["candidate_exact"] - f["baseline_exact"] for f in folds)
    result = {"positions": len(rows), "games": len({x[0]["game"] for x in rows}),
              "weighted_nll_delta": delta, "exact_delta": exact_delta,
              "passes_pilot_gate": delta <= -.005 and exact_delta > 0,
              "promoted": False, "folds": folds}
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
