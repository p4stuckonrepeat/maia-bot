"""Measure off-book choice distributions on collect_styles JSONL, without sampling.

Use the same input under both revisions. Stockfish is an optional offline
reference only. See ALTER-EGO.md for the corpus and comparison commands.
"""
import argparse
from collections import defaultdict
from contextlib import ExitStack
import json
from pathlib import Path

import chess
import chess.engine
import numpy as np

from profiles import extension_play, toby_style
from profiles.players import repertoire


def reference(engine, board, row):
    game = object()
    best = engine.analyse(board, chess.engine.Limit(depth=10), game=game)["pv"][0].uci()
    candidates = [chess.Move.from_uci(m) for m, p in row["policy"].items()
                  if p >= .007 or m in (best, row["played"])]
    lines = engine.analyse(board, chess.engine.Limit(depth=8), root_moves=candidates,
                           multipv=len(candidates), game=game)
    scores = {line["pv"][0].uci(): line["score"].pov(board.turn).score(mate_score=10000)
              for line in lines}
    return best, scores


def audit(args):
    heads = toby_style.load_heads()
    books = json.loads((Path(__file__).resolve().parents[1] / "profiles/alter_egos.json").read_text())
    groups = defaultdict(list)
    with ExitStack() as stack:
        engine = stack.enter_context(chess.engine.SimpleEngine.popen_uci(args.stockfish)) if args.stockfish else None
        cache = stack.enter_context(open(args.scores)) if args.scores else None
        turns = stack.enter_context(open(args.turns))
        for index, line in enumerate(turns):
            row = json.loads(line)
            name, clock = row["name"], row["clock"]
            board = chess.Board()
            for uci in row["moves"]:
                board.push_uci(uci)
            if cache:
                gid, ply, best, scores = json.loads(next(cache))
                if (gid, ply) != (row["gid"], board.ply()):
                    raise ValueError(f"Unpaired scores on row {index+1}")
            if repertoire(books[name], board):
                continue
            ucis = list(row["policy"])
            moves = [chess.Move.from_uci(u) for u in ucis]
            if set(moves) != set(board.legal_moves):
                raise ValueError(f"Policy mismatch on row {index+1}")
            control = "bullet" if name == "hikaru" else "rapid"
            raw = list(row["policy"].values())
            weights = toby_style.weights(board, moves, raw, clock, control, heads[name])
            adjusted = extension_play.adjust(name, board, moves, weights, clock)
            p = np.asarray(adjusted) / sum(adjusted)
            played = ucis.index(row["played"])
            stats = dict(favorite=max(p), sampled_match=p[played], log_loss=-np.log(p[played]),
                         brier=1 - 2*p[played] + p@p)
            if engine:
                best, scores = reference(engine, board, row)
            if engine or cache:
                peak = max(scores.values())
                loss = np.array([peak - scores.get(u, peak) for u in ucis])
                stats.update(engine_top=p[ucis.index(best)], human_top=float(best == row["played"]),
                             **{f"loss_{cp}": p[loss >= cp].sum() for cp in (50, 150)},
                             unscored=sum(v for u, v in zip(ucis, p) if u not in scores))
            groups[name, "all"].append(stats)
            if args.split:
                groups[name, "first" if index < args.split else "rest"].append(stats)
    for (name, part), rows in sorted(groups.items()):
        print(name, part, len(rows), json.dumps({
            key: round(float(np.mean([r[key] for r in rows])), 6) for key in rows[0]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns")
    parser.add_argument("--split", type=int)
    refs = parser.add_mutually_exclusive_group()
    refs.add_argument("--stockfish", help="Path to offline engine")
    refs.add_argument("--scores", help="Paired JSONL of [game id, ply, best UCI, candidate cp by UCI]")
    audit(parser.parse_args())
