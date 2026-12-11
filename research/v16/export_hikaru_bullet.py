"""Fit the bounded Hikaru Bullet residual from the cached public archive."""
import argparse
import json
from pathlib import Path

import torch

from research.v16.hikaru_blitz import encode, fit, positions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cutoff", default="2027-01")
    args = parser.parse_args()
    torch.set_num_threads(2)
    archives = sorted(args.archive.glob("*.json.gz"))
    rows = [encode(board, move) for mode, _, board, move in positions(archives, args.cutoff)
            if mode == "bullet"]
    model = fit(rows)
    state = {name: value.tolist() for name, value in model.state_dict().items()}
    args.output.write_text(json.dumps({"games": len(rows), "state": state}, indent=2) + "\n")


if __name__ == "__main__":
    main()
