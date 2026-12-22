"""Offline paired Tal/Hikaru audit. Run as python -m tools.verify_distribution."""

from __future__ import annotations

import argparse
import itertools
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

from bot.blunder import BLUNDER_CP, BlunderConfig
from bot.book import Book
from bot.engine import Guard, Maia
from bot.main import Bot, Decision
from bot.memory import LineMemory, MemoryConfig, position_hash, style_tag
from bot.session import Session
from bot.style_memory import MIN_PLIES, StyleMemory
from bot.timing import TimingConfig, is_forced, sample_think_time
from tools.style_audit import SIGNAL, profile_summary

ROOT = Path(__file__).resolve().parents[1]
BINS = (1, 2, 4, 8, 16, 32)
RATE_TOLERANCE = 0.015
ACCURATE_CP = 30
CLIP_CP = 1000
JUDGE_NODES = 5000


def band_limits(elo: int) -> tuple[float, float]:
    """Inclusive percentage-point tolerance around the specified schedule."""
    rate = BlunderConfig(elo).rate
    return round(rate - RATE_TOLERANCE, 8), round(rate + RATE_TOLERANCE, 8)


@dataclass(frozen=True)
class Gates:
    """Exploratory screening values, not confidence bounds on human behavior."""

    tail_ratio_min: float = 2.0
    log_qq_min: float = 0.95
    correlation_min: float = 0.25
    forced_mean_max: float = 1.0
    blunder_min: float = band_limits(2000)[0]
    blunder_max: float = band_limits(2000)[1]

    def check(self, data: dict) -> dict[str, bool]:
        return {
            "tail": data["tail_ratio"] >= self.tail_ratio_min,
            "log_shape": data["log_qq"] >= self.log_qq_min,
            "correlation": min(data["r"], data["elapsed_r"]) > self.correlation_min,
            "forced": data["forced_n"] > 0
            and max(data["forced_mean"], data["forced_elapsed_mean"])
            < self.forced_mean_max,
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
    judge: chess.engine.SimpleEngine,
    board: chess.Board,
    old: chess.Move,
    move: chess.Move,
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
    schedule_rng = random.Random(args.seed)
    with ExitStack() as stack:
        guard, legacy = (Guard(args.stockfish, threads=1) for _ in range(2))
        stack.callback(guard.close)
        stack.callback(legacy.close)
        judge = chess.engine.SimpleEngine.popen_uci(args.stockfish)
        stack.callback(judge.quit)
        for profile in ("tal", "hikaru"):
            cfg = yaml.safe_load((ROOT / f"config-{profile}.yml").read_text())
            cfg["maia"]["elo"] = args.elo
            model = Maia(
                cfg["maia"]["model"], str(args.models / cfg["maia"]["checkpoint"])
            )
            bot = Bot(
                SimpleNamespace(cfg=cfg), None, model, guard, profile, Book(path="")
            )
            # Hold session quality at normal for both selectors.
            bot.session = Session(
                bot.session.config, bot.session.config.min_games, 0, 0
            )
            bot.session_rng.seed(args.seed)
            bot.blunder_rng = schedule_rng
            previous_cfg = dict(cfg)
            del previous_cfg["blunder"]
            previous_cfg["style_memory"] = dict(cfg["style_memory"])
            del previous_cfg["style_memory"]["band_weights"]
            previous_cfg["timing"] = dict(
                cfg["timing"], jitter_sec=0.8, entropy_slope=2.0
            )
            previous_cfg["quality_filter"] = dict(
                cfg["quality_filter"], max_loss_cp=250
            )
            previous_bot = Bot(
                SimpleNamespace(cfg=previous_cfg),
                None,
                model,
                legacy,
                profile,
                Book(path=""),
            )
            previous_bot.session = bot.session
            previous_bot.session_rng.seed(args.seed)
            players.append((bot, previous_bot))
        rows = []
        game = 0
        with args.log.open("w") as out:
            while len(rows) < args.moves:
                game += 1
                board = chess.Board()
                previous, previous_old = {}, {}
                while len(rows) < args.moves and not board.is_game_over(
                    claim_draw=True
                ):
                    bot, old_bot = players[(board.ply() + game) % 2]
                    cfg = bot.cfg
                    trace = Decision()
                    timing = TimingConfig.load(cfg["timing"])
                    state, torch_state = random.getstate(), torch.get_rng_state()
                    start = time.monotonic()
                    old_trace = Decision()
                    old, _, _, old_prob = old_bot.pick_move(
                        str(game), board, {}, board.turn, args.elo, trace=old_trace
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
                    target += trace.memory.bump
                    previous[bot.me] = target
                    old_target = sample_think_time(
                        TimingConfig.load(old_bot.cfg["timing"]),
                        args.elo,
                        old_trace.complexity,
                        forced=is_forced(board, old, old_prob, timing),
                        previous=previous_old.get(bot.me),
                        rng=old_rng,
                    )
                    old_target += old_trace.memory.bump
                    previous_old[bot.me] = old_target
                    row = dict(
                        **trace.record,
                        old_plan_tag=old_trace.record["plan_tag"],
                        blunder_fired=trace.blunder_fired,
                        policy_loss_cp=trace.policy_loss_cp,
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
            sorted(logs),
            [NormalDist().inv_cdf((i + 0.5) / len(logs)) for i in range(len(logs))],
        )
        if spread
        else 0
    )
    elapsed = [
        max(r["old_compute_seconds" if old else "compute_seconds"], t)
        for r, t in zip(rows, times)
    ]
    realized = [t for t, r in zip(elapsed, rows) if r[key]]
    elapsed_r = (
        correlation(elapsed, complexity) if stdev(elapsed) and stdev(complexity) else 0
    )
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
        "r": correlation(times, complexity)
        if stdev(times) and stdev(complexity)
        else 0,
        "forced_n": len(forced),
        "forced_mean": mean(forced) if forced else None,
        "histogram": [
            sum(a <= x < b for x in times)
            for a, b in zip((0, *BINS), (*BINS, math.inf))
        ],
        "blunders_by_game": [
            sum(
                r["old_loss" if old else "loss"] >= BLUNDER_CP
                for r in rows
                if r["game"] == g
            )
            for g in sorted({r["game"] for r in rows})
        ],
        "blunder_rate": mean(x >= BLUNDER_CP for x in losses),
        "accuracy": mean(x <= ACCURATE_CP for x in losses),
        "acpl": mean(losses),
        "loss_variance": variance(losses),
    }


# Screening tolerances for the paired audit, not population estimates.
WINDOW = 20
LOOKUPS = 2000
PROBE_GAMES = 15
MIN_STABILITY = 0.70
FORGET_RANGE = (0.05, 0.10)
REUSE_RANGE = (0.90, 0.95)
MEDIAN_SCALE = (0.5, 1.5)
ACCURACY_DRIFT = 0.10
VARIANCE_SCALE = (0.5, 2.0)


def stability(rows: list[dict], old: bool, *, moves_only: bool = False) -> float | None:
    """Mean fraction of adjacent unchanged tags in full per-player windows."""
    groups = {}
    windows = []
    for row in rows:
        board = chess.Board(row["fen"])
        tags = groups.setdefault((row["game"], row["profile"]), [])
        # The stateless baseline has no persistent plan. Infer intent from its move.
        tags.append(
            style_tag(board, chess.Move.from_uci(row["old" if old else "move"]))
            if old or moves_only
            else row["plan_tag"]
        )
        if len(tags) >= WINDOW:
            window = tags[-WINDOW:]
            windows.append(mean(a == b for a, b in itertools.pairwise(window)))
    return mean(windows) if windows else None


def opening_counts(profile: str, cfg: dict, seed: int) -> dict:
    """Count complete five-ply lines from Book.pick, including archive replies."""
    book = Book(str(ROOT / cfg["openings"]["book"]["path"]))
    style = StyleMemory.start(cfg, book.archive, random.Random(seed))
    result = {}
    for color, name in ((chess.WHITE, "white"), (chess.BLACK, "black")):
        options = style.choices(color)
        old, new = set(), set()
        for game in range(PROBE_GAMES):
            for enabled, observed in ((False, old), (True, new)):
                board = chess.Board()
                book.style_memory = style if enabled else None
                # Follow the selected archive continuation for the opponent.
                # Black first needs an opponent root move to match against.
                if enabled and not options:
                    continue
                line = options[game % len(options)].rows if enabled else ()
                for ply in range(MIN_PLIES):
                    if enabled and board.turn != color:
                        board.push_uci(line[ply][2])
                        continue
                    move, selected = book.pick(
                        (game, board.turn), board, board.turn, cfg
                    )
                    if move is None:
                        break
                    if enabled:
                        line = next(o.rows for o in options if o.name == selected)
                    board.push(move)
                for side in chess.COLORS:
                    book.end((game, side))
                if board.ply() == MIN_PLIES:
                    observed.add(tuple(m.uci() for m in board.move_stack))
        result[name] = {
            "before": len(old),
            "after": len(new),
            "configured": len(options),
        }
    return result


def memory_probes(seed: int) -> dict:
    """Use controlled matching positions and equal-style draw alternatives."""
    profiles = {}
    state = random.getstate()
    try:
        random.seed(seed)
        for profile in ("tal", "hikaru"):
            cfg = yaml.safe_load((ROOT / f"config-{profile}.yml").read_text())
            style = StyleMemory.start(cfg, {}, random.Random(seed))
            memory = LineMemory(
                config=MemoryConfig(**cfg["memory"]), rng=random.Random(seed)
            )
            board = chess.Board()
            move = chess.Move.from_uci("g1f3")
            reused = forgotten = 0
            for _ in range(LOOKUPS):
                memory.remember(board, move, 0, "structure")
                memory.plan = "aggression"
                turn = memory.prepare(board, style)
                forgotten += position_hash(board) not in memory.nodes
                reused += turn.reused and turn.commit(move)["plan_tag"] == "structure"

            # A knight shuffle makes ...Ng8 the third occurrence. ...Nh5 is neutral too.
            for u in ("g1f3", "g8f6", "f3g1", "f6g8", "g1f3", "g8f6", "f3g1"):
                board.push_uci(u)
            draw, other = map(chess.Move.from_uci, ("f6g8", "f6h5"))

            choices = {}
            for cp in (-200, 200):
                turn = LineMemory(config=memory.config).prepare(board, style, cp)
                # A small fixed policy lead breaks ties, so a missing penalty is observable.
                choices[cp] = 0.1 + turn.adjustment(draw) > turn.adjustment(other)

            profiles[profile] = {
                "lookups": LOOKUPS,
                "reuse": reused / LOOKUPS,
                "forget": forgotten / LOOKUPS,
                "accepts_when_losing": choices[-200],
                "accepts_when_winning": choices[200],
                "openings": opening_counts(profile, cfg, seed),
            }
    finally:
        random.setstate(state)
    return profiles


def memory_checks(before: dict, after: dict, probes: dict, elo: int) -> dict[str, bool]:
    """Fail closed for missing windows or degenerate reference variance."""
    anchor = TimingConfig().median(elo)
    checks = {
        "median": anchor * MEDIAN_SCALE[0]
        <= after["median"]
        <= anchor * MEDIAN_SCALE[1],
        "accuracy": abs(after["accuracy"] - before["accuracy"]) <= ACCURACY_DRIFT,
        "eval_curve_variance": 0
        < before["eval_curve_variance"] * VARIANCE_SCALE[0]
        <= after["eval_curve_variance"]
        <= before["eval_curve_variance"] * VARIANCE_SCALE[1],
        "plan_coherence": (after["plan_coherence"] or 0.0) >= MIN_STABILITY,
    }
    for profile, p in probes.items():
        checks.update(
            {
                f"{profile}_reuse": REUSE_RANGE[0] <= p["reuse"] <= REUSE_RANGE[1],
                f"{profile}_forget": FORGET_RANGE[0] <= p["forget"] <= FORGET_RANGE[1],
                f"{profile}_draw": p["accepts_when_losing"]
                and not p["accepts_when_winning"],
                f"{profile}_openings": all(
                    o["after"] == o["configured"] == 2 for o in p["openings"].values()
                ),
            }
        )
    return checks


def retime(rows: list[dict], seed: int) -> list[dict]:
    """Resample the clock only. The offline selector never reads the sampled times."""
    rng = random.Random(seed)
    previous = {}
    configs = {
        name: yaml.safe_load((ROOT / f"config-{name}.yml").read_text())
        for name in SIGNAL
    }
    updated = []
    for row in rows:
        key = (row["game"], row["profile"])
        cfg = configs[row["profile"]]
        seconds = sample_think_time(
            TimingConfig.load(cfg["timing"]),
            row["elo"],
            row["complexity"],
            forced=row["is_forced"],
            previous=previous.get(key),
            rng=rng,
        )
        if row["is_repetition"] or row["plan_reused"]:
            seconds += cfg["memory"]["repetition_timing_bump_sec"]
        previous[key] = seconds
        updated.append(row | {"think_time": seconds})
    return updated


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
    parser.add_argument(
        "--replay", action="store_true", help="Audit an existing raw log"
    )
    parser.add_argument(
        "--retime",
        type=Path,
        help="Replay current timing on the frozen log, saving to another JSONL",
    )
    parser.add_argument(
        "--replicate",
        type=Path,
        help="Pool a second replay of equal length at the next seed, preserving both samples",
    )
    args = parser.parse_args()
    if args.replicate and (not args.replay or args.retime):
        parser.error("--replicate requires replay of two completed logs")
    if args.retime and (not args.replay or args.retime.resolve() == args.log.resolve()):
        parser.error("--retime requires --replay and a different output file")
    if not 100 <= args.moves <= 300:
        parser.error("--moves must be 100–300")
    if args.blunder_range is None:
        args.blunder_range = band_limits(args.elo)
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
    if args.retime:
        rows = retime(rows, args.seed)
        args.retime.write_text("".join(json.dumps(row) + "\n" for row in rows))
    samples = [rows]
    if args.replicate:
        replicate = [
            json.loads(line) for line in args.replicate.read_text().splitlines()
        ]
        if len(replicate) != args.moves or any(
            (r["elo"], r["seed"]) != (args.elo, args.seed + 1) for r in replicate
        ):
            parser.error("Incomplete replicate or mismatched rating/seed")
        samples.append(replicate)
        # Game numbers restart per seed. Never cross a run boundary in a plan window.
        offset = max(r["game"] for r in rows)
        rows = rows + [r | {"game": r["game"] + offset} for r in replicate]
    old, new = summarize(rows, True), summarize(rows, False)
    gates = Gates(blunder_min=args.blunder_range[0], blunder_max=args.blunder_range[1])
    checks = gates.check(new)
    lower, upper = band_limits(args.elo)
    if tuple(args.blunder_range) != (lower, upper):
        checks["band_target"] = lower <= new["blunder_rate"] <= upper
    checks["timing_target"] = 0.4 <= new["r"] <= 0.5
    probes = {}
    if all("plan_tag" in row for row in rows):
        probes = memory_probes(args.seed)
        old["plan_coherence"] = (
            stability([r | {"plan_tag": r["old_plan_tag"]} for r in rows], False)
            if all("old_plan_tag" in r for r in rows)
            else None
        )
        new["plan_coherence"] = stability(rows, False)
        old["move_tag_stability"] = stability(rows, True)
        new["move_tag_stability"] = stability(rows, False, moves_only=True)
        checks.update(memory_checks(old, new, probes, args.elo))
    else:
        # Keep archived timing/quality logs readable without certifying absent memory data.
        checks["memory_trace_present"] = False
    styles = {}
    for profile in SIGNAL:
        baseline = profile_summary(rows, profile, args.elo, old=True)
        updated = profile_summary(rows, profile, args.elo)
        styles[profile] = {"before": baseline, "after": updated}
        checks[f"{profile}_style_credibility"] = updated["credibility"]["passed"]
    print(
        json.dumps(
            {
                "elo": args.elo,
                "seed": args.seed,
                "moves": len(rows),
                "bins_seconds": BINS,
                "gates": vars(gates),
                "samples": [
                    {
                        "seed": sample[0]["seed"],
                        "moves": len(sample),
                        "scheduled": sum(bool(r.get("blunder_fired")) for r in sample),
                        "observed": sum(r["loss"] >= BLUNDER_CP for r in sample),
                        "r": summarize(sample, False)["r"],
                    }
                    for sample in samples
                ],
                "target": BlunderConfig(args.elo).rate,
                "scheduled_rate": mean(bool(r.get("blunder_fired")) for r in rows),
                "scheduled_at_least_150": sum(
                    bool(r.get("blunder_fired")) and r["loss"] >= BLUNDER_CP
                    for r in rows
                ),
                "ordinary_at_least_150": sum(
                    not r.get("blunder_fired") and r["loss"] >= BLUNDER_CP for r in rows
                ),
                "scheduled_moves": sum(bool(r.get("blunder_fired")) for r in rows),
                "interventions": sum(r["intervention"] for r in rows),
                "changed_choices": sum(r["old"] != r["move"] for r in rows),
                "before": old,
                "after": new,
                "checks": checks,
                "memory_probes": probes,
                "style_profiles": styles,
            },
            indent=2,
        )
    )
    if not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
