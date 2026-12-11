"""Fit Hikaru move preferences on Bullet and test transfer into native Blitz."""
import argparse
import gzip
import hashlib
import io
import json
import math
from pathlib import Path

import chess
import chess.pgn
import torch

from research.v6_independent.foundation_loader import load
from tal.v11_policy import bullet_emergency_prior


def positions(archives, cutoff, *, blitz_calibration_start=None):
    seen = set()
    for path in archives:
        month = path.name[:7]
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            for record in json.load(handle):
                mode = record["time_class"]
                if month < cutoff:
                    accepted = mode == "bullet" or (
                        mode == "blitz" and blitz_calibration_start is not None
                        and month >= blitz_calibration_start
                    )
                else:
                    accepted = mode == "blitz"
                if not accepted:
                    continue
                game = chess.pgn.read_game(io.StringIO(record["pgn"]))
                if game is None or game.errors:
                    continue
                side = next((color for color, tag in ((True, "White"), (False, "Black"))
                             if game.headers.get(tag, "").casefold() == "hikaru"), None)
                if side is None:
                    continue
                moves = list(game.mainline_moves())
                board = game.board()
                signature = board.fen() + " " + " ".join(m.uci() for m in moves)
                gid = hashlib.sha256(signature.encode()).hexdigest()
                if gid in seen:
                    continue
                seen.add(gid)
                candidates = [i for i in range(24, min(100, len(moves)))
                              if (board.turn if i % 2 == 0 else not board.turn) == side]
                if not candidates:
                    continue
                pick = candidates[int(gid[:8], 16) % len(candidates)]
                for move in moves[:pick]:
                    board.push(move)
                if board.legal_moves.count() > 1:
                    yield ("blitz_calibration" if mode == "blitz" and month < cutoff else mode), gid, board, moves[pick]


def encode(board, actual, prior=None):
    if prior is None:
        prior = bullet_emergency_prior(board)
    moves = sorted(prior)
    logits = torch.tensor([math.log(max(prior[u], 1e-12)) for u in moves])
    rows = []
    previous = board.peek() if board.move_stack else None
    for uci in moves:
        move = chess.Move.from_uci(uci)
        piece = board.piece_type_at(move.from_square)
        victim = board.piece_type_at(move.to_square) or 0
        rows.append([
            min(board.fullmove_number, 50) / 50, len(moves) / 60,
            float(board.is_check()), float(board.gives_check(move)), float(board.is_capture(move)),
            victim / 6, float(bool(previous and previous.to_square == move.to_square)),
            float(board.is_castling(move)), float(move.to_square in chess.SquareSet(chess.BB_CENTER)),
            *(float(piece == n) for n in range(1, 7)),
        ])
    return logits, torch.tensor(rows), moves.index(actual.uci())


def fit(rows, *, model=None, epochs=3, learning_rate=.008):
    torch.manual_seed(1616)
    if model is None:
        model = torch.nn.Sequential(torch.nn.Linear(rows[0][1].shape[-1], 12),
                                    torch.nn.Tanh(), torch.nn.Linear(12, 1, bias=False))
        torch.nn.init.zeros_(model[-1].weight)
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=.05)
    for _ in range(epochs):
        order = torch.randperm(len(rows)).tolist()
        for start in range(0, len(rows), 128):
            batch = [rows[i] for i in order[start:start + 128]]
            logits = torch.nn.utils.rnn.pad_sequence([r[0] for r in batch], batch_first=True, padding_value=-torch.inf)
            inputs = torch.nn.utils.rnn.pad_sequence([r[1] for r in batch], batch_first=True)
            targets = torch.tensor([r[2] for r in batch])
            adjustment = .25 * model(inputs).squeeze(-1).tanh()
            loss = torch.nn.functional.cross_entropy(logits + adjustment, targets) + .25 * adjustment.square().mean()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    return model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cutoff", default="2026-10")
    args = parser.parse_args()
    torch.set_num_threads(2)
    from chessds_dsc.predictor import PositionInput

    training = []
    evaluation = []
    archives = sorted(args.archive.glob("*.json.gz"))
    for mode, gid, board, actual in positions(archives, args.cutoff):
        record = (gid, board, actual)
        (training if mode == "bullet" else evaluation).append(record)
    heldout = sorted(evaluation, key=lambda row: row[0])[:48]
    fens = {" ".join(b.fen().split()[:4]) for _, b, _ in heldout}
    examples = [encode(b, m) for _, b, m in training if " ".join(b.fen().split()[:4]) not in fens]
    if not examples or not heldout:
        raise ValueError("Both pre-cutoff Bullet training and later Blitz evaluation are required")
    print(f"{len(examples)} Bullet games, {len(heldout)} Blitz holdouts", flush=True)
    model = fit(examples)
    net = load(args.checkpoint, "dsc-150m", threads=2).net
    scores = {"baseline": {"exact": 0, "nll": 0.}, "candidate": {"exact": 0, "nll": 0.}}
    with torch.no_grad():
        for start in range(0, len(heldout), 6):
            group = heldout[start:start + 6]
            predictions = net.predict_batch([PositionInput(b, time_control="blitz") for _, b, _ in group])
            for (_, b, actual), prediction in zip(group, predictions, strict=True):
                prior, features, target = encode(b, actual, prediction.moves)
                after = prior + .25 * model(features).squeeze(-1).tanh()
                for name, logits in (("baseline", prior), ("candidate", after)):
                    scores[name]["exact"] += int(logits.argmax()) == target
                    scores[name]["nll"] -= float(logits.log_softmax(0)[target]) / len(heldout)
    result = {"cutoff": args.cutoff, "cached_months": len(archives),
              "bullet_training_games": len(examples), "blitz_holdout_games": len(heldout),
              "scores": scores, "promoted": False}
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
