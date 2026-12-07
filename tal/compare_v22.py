"""Offline comparison on the existing development split; never promotes a model."""
import argparse
import json
import random
from pathlib import Path
import torch
from maia3.uci import Maia3UCIEngine, parse_args
from tal.train import DEVICE, Encoder, download_games, tal_games
from tal.protocol import partition, fingerprint
from tal.imitate import build_book
from tal.benchmark_v2 import evaluate

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--reference", required=True)
    p.add_argument("--candidates", required=True)
    p.add_argument("--positions", type=int, default=2500)
    args = p.parse_args()
    train, val, test = partition(tal_games(download_games()))
    manifest = fingerprint(train, val, test)
    order = list(range(len(val)))
    random.Random(29).shuffle(order)
    items = []
    for gi in order:
        items.extend((gi, ply) for ply in range(len(val[gi]["moves"]))
                     if (ply % 2 == 0) == bool(val[gi]["tal"]))
        if len(items) >= args.positions:
            break
    if not items:
        raise RuntimeError("Empty development split")
    book = build_book(train)
    eng = Maia3UCIEngine(parse_args(["--model", "maia3-79m", "--device", DEVICE]))
    eng.ensure_model_loaded()
    enc = Encoder(eng)
    paths = [("v2.1-reference", Path(args.reference))]
    paths += [(f.parent.name, f) for f in sorted(Path(args.candidates).glob("**/candidate.pt"))]
    if len(paths) < 3:
        raise RuntimeError("Both experimental candidates are required")
    report = {"split": "existing validation/development", "split_fingerprint": manifest,
              "note": "Teacher-forced predictions only; not a new independent test or proof of combination discovery.", "models": {}}
    for label, path in paths:
        ck = torch.load(path, map_location=DEVICE, weights_only=True)
        if ck["info"].get("split_fingerprint") != manifest:
            raise RuntimeError(f"Split mismatch: {label}")
        eng.model.load_state_dict(ck["model_state_dict"])
        metrics = evaluate(eng.model, enc, val, items, book)
        report["models"][label] = {"training": ck["info"], "metrics": metrics}
        print(label)
        for group in ("all", "middlegame", "endgame", "out-of-book", "era:pre-1960",
                      "era:1960-61", "three-consecutive-decisions"):
            row = metrics.get(group)
            if row and row["n"]:
                print(f"  {group}: top1 {row['top1']/row['n']:.1%} (n={row['n']})")
    Path("tal-v22-development.json").write_text(json.dumps(report, indent=2))
    print("Development comparison only. No checkpoint promoted.")

if __name__ == "__main__":
    main()
