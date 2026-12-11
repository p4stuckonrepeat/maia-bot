"""Offline Rapid neural residual evaluated on games excluded from each fit."""
import argparse
import json
import math
from pathlib import Path

import chess
import torch

from research.v6_independent.foundation_loader import load
from research.v11.benchmark import replay
from research.v14.train_personalized import prepare
from tal.v10_style import features


def make_examples(net, rows):
    from chessds_dsc.predictor import PositionInput

    examples = []
    for start in range(0, len(rows), 6):
        group = rows[start:start + 6]
        boards = [replay(row) for row in group]
        predictions = net.predict_batch([PositionInput(b, time_control="rapid") for b in boards])
        for row, board, predicted in zip(group, boards, predictions, strict=True):
            moves = sorted(predicted.moves)
            logits = torch.tensor([math.log(max(predicted.moves[u], 1e-12)) for u in moves])
            inputs = torch.tensor([features(board, chess.Move.from_uci(u)) for u in moves])
            examples.append((row, logits, inputs, moves.index(row["actual"])))
    return examples


def fold(training, evaluation):
    torch.manual_seed(1601)
    model = torch.nn.Sequential(torch.nn.Linear(training[0][2].shape[-1], 12), torch.nn.Tanh(),
                                torch.nn.Linear(12, 1, bias=False))
    torch.nn.init.zeros_(model[-1].weight)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.015, weight_decay=.05)
    logits = torch.nn.utils.rnn.pad_sequence([x[1] for x in training], batch_first=True, padding_value=-torch.inf)
    inputs = torch.nn.utils.rnn.pad_sequence([x[2] for x in training], batch_first=True)
    target = torch.tensor([x[3] for x in training])
    for _ in range(20):
        adjustment = .35 * model(inputs).squeeze(-1).tanh()
        loss = torch.nn.functional.cross_entropy(logits + adjustment, target) + .25 * adjustment.square().mean()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()

    result = {"positions": len(evaluation), "baseline_exact": 0, "candidate_exact": 0,
              "baseline_nll": 0., "candidate_nll": 0.}
    with torch.no_grad():
        for _, base, x, actual in evaluation:
            candidate = base + .35 * model(x).squeeze(-1).tanh()
            for name, scores in (("baseline", base), ("candidate", candidate)):
                result[name + "_exact"] += int(scores.argmax()) == actual
                result[name + "_nll"] -= float(scores.log_softmax(0)[actual]) / len(evaluation)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    train, development, meta = prepare(Path("research/v11/assets/Tal.zip"))
    rows = [r for r in train + development if r["mode"] == "rapid"]
    net = load(args.checkpoint, "dsc-150m", threads=2).net
    examples = make_examples(net, rows)
    folds = []
    for gid in sorted({r["game"] for r in rows}):
        test = [x for x in examples if x[0]["game"] == gid]
        fens = {" ".join(x[0]["fen"].split()[:4]) for x in test}
        prefixes = {tuple(x[0]["history"][:24]) for x in test}
        fitting = [x for x in examples if x[0]["game"] != gid
                   and " ".join(x[0]["fen"].split()[:4]) not in fens
                   and tuple(x[0]["history"][:24]) not in prefixes]
        if not fitting:
            raise ValueError("No training data after holdout exclusions")
        folds.append({"game": gid, "training_positions": len(fitting), **fold(fitting, test)})
    mean_delta = sum(f["candidate_nll"] - f["baseline_nll"] for f in folds) / len(folds)
    exact_delta = sum(f["candidate_exact"] - f["baseline_exact"] for f in folds)
    result = {**meta, "games": len(folds), "positions": len(rows),
              "game_mean_nll_delta": mean_delta, "exact_delta": exact_delta,
              "passes_pilot_gate": mean_delta <= -.005 and exact_delta >= 0,
              "promoted": False, "folds": folds}
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "folds"}, indent=2))


if __name__ == "__main__":
    main()
