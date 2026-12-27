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


def reference(engine, board, row, min_prior):
    game = object()
    best = engine.analyse(board, chess.engine.Limit(depth=10), game=game)["pv"][0].uci()
    candidates = [chess.Move.from_uci(m) for m, p in row["policy"].items()
                  if p >= min_prior or m in (best, row["played"])]
    lines = engine.analyse(board, chess.engine.Limit(depth=8), root_moves=candidates,
                           multipv=len(candidates), game=game)
    scores = {line["pv"][0].uci(): line["score"].pov(board.turn).score(mate_score=10000)
              for line in lines}
    return best, scores


def idea_stats(board, moves, p, loss):
    # Keep one classifier fixed when comparing different selectors.
    from profiles.extension_plans import ideas
    reasons = ideas(board, moves, range(len(moves)), extension_play.recent(board))
    tactical = {"fork", "forcing check", "king attack", "knight post", "threat",
                "pawn break", "passed pawn", "prepared"}
    active = np.array([reasons[i] in tactical for i in range(len(moves))])
    unclear = np.array([reasons[i] in ("", "check", "repeat", "reversal") for i in range(len(moves))])
    moderate = (loss >= 50) & (loss < 150)
    previous = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    back = sum(w for w, m in zip(p, moves)
               if previous and m.from_square == previous.to_square and m.to_square == previous.from_square
               and not board.is_check() and not board.is_capture(m) and not board.gives_check(m)
               and not board.is_attacked_by(not board.turn, m.from_square))
    return dict(active=p[active].sum(), active_50_149=p[moderate & active].sum(),
                unclear_50_149=p[moderate & unclear].sum(), quiet_return=back)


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
            if not np.isfinite(p).all() or p.min() < 0 or not np.isclose(p.sum(), 1):
                raise ValueError(f"Invalid probabilities on row {index+1}")
            # A single omitted human move makes full-sample log loss infinite.
            stats = dict(favorite=max(p), sampled_match=p[played], omitted=float(p[played] == 0),
                         log_loss=-np.log(p[played]) if p[played] else np.inf,
                         brier=1 - 2*p[played] + p@p)
            if engine:
                best, scores = reference(engine, board, row, args.min_prior)
            if engine or cache:
                peak = max(scores.values())
                loss = np.array([peak - scores.get(u, peak) for u in ucis])
                if args.ideas:
                    stats.update(idea_stats(board, moves, p, loss))
                stats.update(engine_top=p[ucis.index(best)], human_top=float(best == row["played"]),
                             **{f"loss_{cp}": p[loss >= cp].sum() for cp in (50, 150)},
                             unscored=sum(v for u, v in zip(ucis, p) if u not in scores))
            groups[name, "all"].append(stats)
            if args.split:
                groups[name, "first" if index < args.split else "rest"].append(stats)
    for (name, part), rows in sorted(groups.items()):
        report = {key: round(float(np.mean([r[key] for r in rows])), 6) for key in rows[0]}
        if report["omitted"]:
            report["log_loss"] = "infinite"
        print(name, part, len(rows), json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("turns")
    parser.add_argument("--split", type=int)
    parser.add_argument("--ideas", action="store_true", help="Group measured inaccuracies by move idea")
    parser.add_argument("--min-prior", type=float, default=.007, help="Raw Toby cutoff for offline scoring")
    refs = parser.add_mutually_exclusive_group()
    refs.add_argument("--stockfish", help="Path to offline engine")
    refs.add_argument("--scores", help="Paired JSONL of [game id, ply, best UCI, candidate cp by UCI]")
    args = parser.parse_args()
    if args.ideas and not (args.scores or args.stockfish):
        parser.error("--ideas requires --scores or --stockfish")
    audit(args)
