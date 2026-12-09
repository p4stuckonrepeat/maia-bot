"""Paired development diagnostic: identical native model, with/without causal history."""
import argparse
import json
import math
from pathlib import Path
import time

import chess
import numpy as np


def summarize(rows, field):
    return {"positions": len(rows), "exact_matches": sum(r[field] == r["actual"] for r in rows),
            "top1": sum(r[field] == r["actual"] for r in rows)/len(rows),
            "nll": sum(r[field+"_nll"] for r in rows)/len(rows)}


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--cache", type=Path, required=True)
    a.add_argument("--checkpoint", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--search-cases", type=int, default=8)
    args = a.parse_args()
    from research.v6_independent.foundation_loader import load
    from research.v6_independent.long_horizon import legal_distribution, ranked
    from research.v6_independent.adaptive_research_v72 import ResearchPolicy
    from tal.v10_policy import Tal10
    from chessds_dsc.predictor import PositionInput
    ref = load(args.checkpoint, "dsc-150m", threads=2)
    data = json.loads((args.cache/"validation.json").read_text())
    rows = []
    for i in range(0, len(data), 8):
        batch = data[i:i+8]
        boards = [chess.Board(r["fen"]) for r in batch]
        preds = ref.net.predict_batch([PositionInput(b) for b in boards])
        for r, b, pred in zip(batch, boards, preds, strict=True):
            p = legal_distribution(b, pred)
            actual = r["moves"][r["target"]]
            full = dict(zip(r["moves"], r["probabilities"], strict=True))
            rows.append({"game": r["game"], "actual": actual,
                         "history": ranked(full, 1)[0], "history_nll": -math.log(max(1e-12, full[actual])),
                         "no_history": ranked(p, 1)[0], "no_history_nll": -math.log(max(1e-12, p[actual]))})
        if i % 80 == 0:
            print(f"history diagnostic {min(i+8, len(data))}/{len(data)}", flush=True)
    groups = sorted({r["game"] for r in rows})
    sums = np.array([[sum((r["history"] == r["actual"])-(r["no_history"] == r["actual"]) for r in rows if r["game"] == g),
                      sum(r["game"] == g for r in rows)] for g in groups])
    rng = np.random.default_rng(101010)
    draw = sums[rng.integers(len(sums), size=(3000, len(sums)))].sum(1)
    report = {"kind": "development_history_ablation", "history": summarize(rows, "history"),
              "no_history": summarize(rows, "no_history"), "games": len(groups),
              "paired_match_delta_game_bootstrap95": np.quantile(draw[:, 0]/draw[:, 1], [.025, .975]).tolist(),
              "limits": ["Same cached development validation as the residual experiment, not an independent test.",
                         "Native root policy only; this history ablation does not measure full v7.2 search strength.",
                         "No human Elo or detector evasion measurement."], "rows": rows, "search_smoke": []}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2)+"\n")
    old, new = ResearchPolicy(ref), Tal10(ref)
    # Fixed evenly spaced cases; not selected on observed model improvements.
    for i in [j*len(data)//args.search_cases for j in range(args.search_cases)]:
        r = data[i]
        b = chess.Board()
        for u in r["history"]:
            b.push_uci(u)
        started = time.monotonic()
        previous = old(chess.Board(b.fen()))
        old_ms = round(1000*(time.monotonic()-started), 1)
        moves = {}
        for mode in ("bullet", "blitz", "rapid", "classical"):
            u = new.select(b, mode)
            if chess.Move.from_uci(u) not in b.legal_moves:
                raise ValueError("illegal v10 search output")
            moves[mode] = {"uci": u, "search": new.last_stats}
        report["search_smoke"].append({"game": r["game"], "fen": b.fen(), "actual": r["moves"][r["target"]],
                                         "v72_no_history": previous, "v72_ms": old_ms, "v10": moves})
        args.out.write_text(json.dumps(report, indent=2)+"\n")
        print("search case", len(report["search_smoke"]), "of", args.search_cases, flush=True)
    print(json.dumps({k: report[k] for k in ("history", "no_history", "paired_match_delta_game_bootstrap95")}, indent=2))


if __name__ == "__main__":
    main()
