"""Compare Bullet pretraining and Blitz fine-tuning on fresh Hikaru games."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import random

import torch

from research.v6_independent.foundation_loader import load
from research.v16.hikaru_blitz import encode, fit, positions

CUTOFF = "2026-10"
CALIBRATION_START = "2026-07"
MAX_CALIBRATION = 192
HOLDOUT = 96


def placement(board):
    return " ".join(board.fen().split()[:4])


def sample_key(entry):
    return hashlib.sha256(("hikaru-blitz-calibration-v1:" + entry[0]).encode()).hexdigest()


@torch.no_grad()
def native_examples(net, rows):
    from chessds_dsc.predictor import PositionInput

    for start in range(0, len(rows), 8):
        group = rows[start:start + 8]
        predictions = net.predict_batch([PositionInput(b, time_control="blitz") for _, b, _ in group])
        for (_, board, actual), prediction in zip(group, predictions, strict=True):
            yield encode(board, actual, prediction.moves)


def interval(deltas):
    rng = random.Random(16016)
    n = len(deltas)
    means = sorted(sum(rng.choices(deltas, k=n)) / n for _ in range(4000))
    return [means[100], means[3899]]


@torch.no_grad()
def score(examples, models):
    losses = {name: [] for name in models}
    hits = {name: 0 for name in models}
    for base, features, target in examples:
        for name, model in models.items():
            logits = base if model is None else base + .25 * model(features).squeeze(-1).tanh()
            hits[name] += int(logits.argmax()) == target
            losses[name].append(-float(logits.log_softmax(0)[target]))
    return {
        name: {
            "exact": hits[name],
            "nll": sum(values) / len(values),
            "delta_vs_native_nll_ci95": interval([
                a - b for a, b in zip(values, losses["native"], strict=True)
            ]),
        } for name, values in losses.items()
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    torch.set_num_threads(2)
    datasets = {"bullet": [], "blitz_calibration": [], "blitz": []}
    archives = sorted(args.archive.glob("*.json.gz"))
    for mode, gid, board, actual in positions(archives, CUTOFF, blitz_calibration_start=CALIBRATION_START):
        datasets[mode].append((gid, board, actual))

    # The first experiment selected its 48 games by plain game hash.
    old_eval = sorted(datasets["blitz"], key=lambda row: row[0])[:48]
    old_ids = {row[0] for row in old_eval}
    old_fens = {placement(board) for _, board, _ in old_eval}
    fresh = [row for row in datasets["blitz"] if row[0] not in old_ids
             and placement(row[1]) not in old_fens]
    holdout = sorted(fresh, key=sample_key)[:HOLDOUT]
    withheld = old_fens | {placement(b) for _, b, _ in holdout}
    calibration = sorted((row for row in datasets["blitz_calibration"] if placement(row[1]) not in withheld),
                         key=sample_key)[:MAX_CALIBRATION]
    withheld |= {placement(b) for _, b, _ in calibration}
    bullet = [r for r in datasets["bullet"] if placement(r[1]) not in withheld]
    if len(holdout) != HOLDOUT or len(calibration) != MAX_CALIBRATION or not bullet:
        raise ValueError("Not enough disjoint Bullet, Blitz calibration or Blitz holdout games")
    print(f"Bullet pretraining: {len(bullet)} games; Blitz calibration: {len(calibration)}; holdout: {len(holdout)}", flush=True)

    bullet_model = fit([encode(b, m) for _, b, m in bullet])
    net = load(args.checkpoint, "dsc-150m", threads=2).net
    calibration_data = list(native_examples(net, calibration))
    models = {
        "native": None,
        "bullet_only": bullet_model,
        "blitz_only": fit(calibration_data, epochs=12, learning_rate=.004),
        "bullet_then_blitz": fit(calibration_data, model=deepcopy(bullet_model), epochs=12, learning_rate=.004),
    }
    scores = score(list(native_examples(net, holdout)), models)
    result = {
        "archive_months": len(archives),
        "blitz_calibration_start": CALIBRATION_START,
        "blitz_holdout_start": CUTOFF,
        "excluded_prior_holdout_games": len(old_ids),
        "bullet_training_games": len(bullet),
        "blitz_calibration_games": len(calibration),
        "blitz_holdout_games": len(holdout),
        "scores": scores,
        "promoted": False,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2), flush=True)


if __name__ == "__main__":
    main()
