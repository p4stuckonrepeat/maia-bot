"""Offline paired Tal/Hikaru audit. Run as python -m tools.verify_distribution."""

from __future__ import annotations

import argparse
import json
import math
import random
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from statistics import NormalDist, correlation, mean, median, quantiles, stdev, variance
from types import SimpleNamespace

import chess
import chess.engine
import torch
import yaml

from bot.book import Book
from bot.engine import Guard, Maia
from bot.main import Bot, Decision
from bot.session import Session
from bot.timing import TimingConfig, is_forced, legacy_seconds, sample_think_time

ROOT = Path(__file__).resolve().parents[1]
BINS = (1, 2, 4, 8, 16, 32)
BLUNDER_CP = 150
ACCURATE_CP = 30
CLIP_CP = 1000
JUDGE_NODES = 5000
# Exploratory ranges from docs/human-play.md. A 1600 cohort proxies for 1500.
BLUNDER_BANDS = {1500: (0.07, 0.13), 2000: (0.05, 0.11), 2200: (0.04, 0.10)}


@dataclass(frozen=True)
class Gates:
    """Exploratory screening values, not confidence bounds on human behavior."""

    tail_ratio_min: float = 2.0
    log_qq_min: float = 0.95
    correlation_min: float = 0.25
    forced_mean_max: float = 1.0
    blunder_min: float = BLUNDER_BANDS[2000][0]
    blunder_max: float = BLUNDER_BANDS[2000][1]

    def check(self, data: dict) -> dict[str, bool]:
        return {
            "tail": data["tail_ratio"] >= self.tail_ratio_min,
            "log_shape": data["log_qq"] >= self.log_qq_min,
            "correlation": min(data["r"], data["elapsed_r"]) > self.correlation_min,
            "forced": data["forced_n"] > 0
            and max(data["forced_mean"], data["forced_elapsed_mean"]) < self.forced_mean_max,
            "blunders": self.blunder_min <= data["blunder_rate"] <= self.blunder_max,
        }


def score(engine: chess.engine.SimpleEngine, board: chess.Board) -> int:
    """Return bounded mover score using the reference's successive-position convention."""
    if board.is_game_over():
        return -CLIP_CP if board.is_checkmate() else 0
    engine.configure({"Clear Hash": None})
    info = engine.analyse(board, chess.engine.Limit(nodes=JUDGE_NODES))
    cp = info["score"].relative.score(mate_score=CLIP_CP)
    return max(-CLIP_CP, min(CLIP_CP, cp))


def evaluate_pair(
    judge: chess.engine.SimpleEngine, board: chess.Board, old: chess.Move, move: chess.Move
) -> dict[str, int]:
    """Record both mover loss and change in the White-perspective evaluation."""
    before = score(judge, board)
    delta = {}
    for m in dict.fromkeys((old, move)):
        board.push(m)
        try:
            delta[m] = -score(judge, board) - before
        finally:
            board.pop()
    sign = 1 if board.turn else -1
    return {
        "loss": max(0, -delta[move]),
        "old_loss": max(0, -delta[old]),
        "eval_change": sign * delta[move],
        "old_eval_change": sign * delta[old],
    }


def collect(args: argparse.Namespace) -> list[dict]:
    """Self-play on the new trajectory. Score the old decision on each shared FEN."""
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    random.seed(args.seed)
    new_rng, old_rng = random.Random(args.seed), random.Random(args.seed)
    players = []
    with ExitStack() as stack:
        guard, legacy = (Guard(args.stockfish, threads=1) for _ in range(2))
        stack.callback(guard.close)
        stack.callback(legacy.close)
        judge = chess.engine.SimpleEngine.popen_uci(args.stockfish)
        stack.callback(judge.quit)
        for profile in ("tal", "hikaru"):
            cfg = yaml.safe_load((ROOT / f"config-{profile}.yml").read_text())
            cfg["maia"]["elo"] = args.elo
            model = Maia(cfg["maia"]["model"], str(args.models / cfg["maia"]["checkpoint"]))
            bot = Bot(SimpleNamespace(cfg=cfg), None, model, guard, profile, Book(path=""))
            # Hold session quality at normal to isolate the filter and timing changes.
            bot.session = Session(bot.session.config, bot.session.config.min_games, 0, 0)
            previous_cfg = dict(cfg, timing={"enabled": False})
            del previous_cfg["quality_filter"]
            previous_bot = Bot(
                SimpleNamespace(cfg=previous_cfg), None, model, legacy, profile, Book(path="")
            )
            previous_bot.session = bot.session
            players.append((bot, previous_bot))
        rows = []
        game = 0
        with args.log.open("w") as out:
            while len(rows) < args.moves:
                game += 1
                board = chess.Board()
                previous = {}
                while len(rows) < args.moves and not board.is_game_over(claim_draw=True):
                    bot, old_bot = players[(board.ply() + game) % 2]
                    cfg = bot.cfg
                    trace = Decision()
                    timing = TimingConfig.load(cfg["timing"])
                    state, torch_state = random.getstate(), torch.get_rng_state()
                    start = time.monotonic()
                    old, _, _, old_prob = old_bot.pick_move(
                        str(game), board, {}, board.turn, args.elo
                    )
                    old_elapsed = time.monotonic() - start
                    random.setstate(state)
                    torch.set_rng_state(torch_state)
                    start = time.monotonic()
                    move, _, _, prob = bot.pick_move(
                        str(game), board, {}, board.turn, args.elo, trace=trace
                    )
                    elapsed = time.monotonic() - start
                    forced = is_forced(board, move, prob, timing)
                    target = sample_think_time(
                        timing,
                        args.elo,
                        trace.complexity,
                        forced=forced,
                        previous=previous.get(bot.me),
                        rng=new_rng,
                    )
                    previous[bot.me] = target
                    old_target = legacy_seconds(
                        None,
                        0,
                        board.ply(),
                        old_prob,
                        board.legal_moves.count(),
                        False,
                        {},
                        old_rng,
                        board,
                        old,
                    )
                    row = dict(
                        game=game,
                        ply=board.ply(),
                        profile=bot.me,
                        fen=board.fen(),
                        complexity=trace.complexity,
                        is_forced=forced,
                        think_time=target,
                        compute_seconds=elapsed,
                        old_time=old_target,
                        old_compute_seconds=old_elapsed,
                        old_forced=is_forced(board, old, old_prob, timing),
                        natural=trace.natural.uci(),
                        old=old.uci(),
                        move=move.uci(),
                        elo=args.elo,
                        seed=args.seed,
                        **evaluate_pair(judge, board, old, move),
                        intervention=trace.intervention,
                    )
                    print(json.dumps(row), file=out, flush=True)
                    rows.append(row)
                    board.push(move)
        return rows


def summarize(rows: list[dict], old: bool) -> dict:
    """Use paired observations. Variance measures per-ply evaluation loss."""
    times = [r["old_time" if old else "think_time"] for r in rows]
    losses = [r["old_loss" if old else "loss"] for r in rows]
    key = "old_forced" if old else "is_forced"
    forced = [t for t, r in zip(times, rows) if r[key]]
    complexity = [r["complexity"] for r in rows]
    p95 = quantiles(times, n=100, method="inclusive")[94]
    logs = [math.log(t) for t, r in zip(times, rows) if not r[key] and t > 0]
    spread = stdev(logs) if len(logs) > 1 else 0
    # Descriptive normal Q-Q correlation on log(non-forced duration), not a p-value.
    qq = (
        correlation(
            sorted(logs), [NormalDist().inv_cdf((i + 0.5) / len(logs)) for i in range(len(logs))]
        )
        if spread
        else 0
    )
    elapsed = [
        max(r["old_compute_seconds" if old else "compute_seconds"], t) for r, t in zip(rows, times)
    ]
    realized = [t for t, r in zip(elapsed, rows) if r[key]]
    elapsed_r = correlation(elapsed, complexity) if stdev(elapsed) and stdev(complexity) else 0
    ordinary = [t for t, r in zip(times, rows) if not r[key]]
    changes = [r["old_eval_change" if old else "eval_change"] for r in rows]
    return {
        "nonforced_median": median(ordinary) if ordinary else None,
        "forced_over_one": sum(t >= 1 for t in realized),
        "elapsed_r": elapsed_r,
        "elapsed_median": median(elapsed),
        "eval_curve_variance": variance(changes),
        "forced_elapsed_mean": None if not realized else mean(realized),
        "median": median(times),
        "p95": p95,
        "tail_ratio": p95 / median(times) if median(times) else 0,
        "log_qq": qq,
        "r": correlation(times, complexity) if stdev(times) and stdev(complexity) else 0,
        "forced_n": len(forced),
        "forced_mean": mean(forced) if forced else None,
        "histogram": [
            sum(a <= x < b for x in times) for a, b in zip((0, *BINS), (*BINS, math.inf))
        ],
        "blunders_by_game": [
            sum(r["old_loss" if old else "loss"] >= BLUNDER_CP for r in rows if r["game"] == g)
            for g in sorted({r["game"] for r in rows})
        ],
        "blunder_rate": mean(x >= BLUNDER_CP for x in losses),
        "accuracy": mean(x <= ACCURATE_CP for x in losses),
        "acpl": mean(losses),
        "loss_variance": variance(losses),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=ROOT)
    parser.add_argument("--stockfish", default="/usr/games/stockfish")
    parser.add_argument("--moves", type=int, default=120)
    parser.add_argument("--elo", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=714)
    parser.add_argument("--log", type=Path, default=Path("moves.jsonl"))
    parser.add_argument(
        "--blunder-range",
        type=float,
        nargs=2,
        metavar=("MIN", "MAX"),
        help="Override the exploratory band for this cohort",
    )
    parser.add_argument("--replay", action="store_true", help="Audit an existing raw log")
    args = parser.parse_args()
    if not 100 <= args.moves <= 300:
        parser.error("--moves must be 100–300")
    if args.blunder_range is None:
        args.blunder_range = BLUNDER_BANDS.get(args.elo)
        if args.blunder_range is None:
            parser.error("Provide --blunder-range MIN MAX for this Elo")
    if not 0 <= args.blunder_range[0] <= args.blunder_range[1] <= 1:
        parser.error("Expected an ordered blunder probability range within [0,1]")
    rows = (
        [json.loads(line) for line in args.log.read_text().splitlines()]
        if args.replay
        else collect(args)
    )
    if len(rows) != args.moves:
        parser.error("Incomplete log")
    if any((row["elo"], row["seed"]) != (args.elo, args.seed) for row in rows):
        parser.error("Log Elo or seed mismatch")
    old, new = summarize(rows, True), summarize(rows, False)
    gates = Gates(blunder_min=args.blunder_range[0], blunder_max=args.blunder_range[1])
    checks = gates.check(new)
    print(
        json.dumps(
            {
                "elo": args.elo,
                "seed": args.seed,
                "moves": len(rows),
                "bins_seconds": BINS,
                "gates": vars(gates),
                "interventions": sum(r["intervention"] for r in rows),
                "changed_choices": sum(r["old"] != r["move"] for r in rows),
                "before": old,
                "after": new,
                "checks": checks,
            },
            indent=2,
        )
    )
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
