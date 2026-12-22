"""Clock-aware decision time, including elapsed inference and search."""

from __future__ import annotations

import math
import random
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass

import chess


@dataclass(frozen=True)
class TimingConfig:
    """Design anchors for ordinary decisions. See docs/human-play.md."""

    enabled: bool = True
    speed: float = 1.0
    medians: tuple[tuple[int, float], ...] = ((1500, 4.5), (2000, 6.5), (2200, 8.5))
    sigma: float = 0.65
    entropy_slope: float = 2.0
    entropy_center: float = 0.48
    forced_move_max_sec: float = 0.9
    obvious_policy: float = 0.8
    fast_candidates: int = 4
    jitter_sec: float = 0.8
    trouble_fraction: float = 0.2
    trouble_elo: int = 35
    clock_share: float = 0.12
    reserve_sec: float = 0.25
    minimum_sec: float = 0.05
    cap_floor: float = 0.65
    increment_share: float = 0.5
    slice_sec: float = 0.1

    @classmethod
    def load(cls, values: Mapping) -> TimingConfig:
        cfg = cls(**{k: values[k] for k in cls.__annotations__ if k in values})
        if not (
            0 < cfg.forced_move_max_sec < 1
            and cfg.slice_sec > 0
            and cfg.fast_candidates >= 2
            and 0 < cfg.cap_floor < 1
            and cfg.minimum_sec > 0
            and cfg.jitter_sec >= 0
            and cfg.sigma > 0
            and cfg.speed > 0
            and 0 < cfg.trouble_fraction <= 1
            and cfg.medians
            and all(t > 0 for _, t in cfg.medians)
            and all(a[0] < b[0] for a, b in zip(cfg.medians, cfg.medians[1:]))
        ):
            raise ValueError("Invalid timing parameters")
        return cfg

    def median(self, elo: int) -> float:
        """Interpolate inside the anchors and hold the nearest endpoint outside."""
        for (lo, a), (hi, b) in zip(self.medians, self.medians[1:]):
            if elo <= hi:
                return a + (b - a) * max(0, elo - lo) / (hi - lo)
        return self.medians[-1][1]

    def pressure(self, clock_ms: int | None, initial_ms: int | None) -> float:
        if clock_ms is None or not initial_ms:
            return 1.0
        return min(1.0, max(0.0, clock_ms / (initial_ms * self.trouble_fraction)))


def is_forced(board: chess.Board, move: chess.Move, probability: float, cfg: TimingConfig) -> bool:
    """Use a same-square response to a capture, not every capture."""
    if board.legal_moves.count() == 1 or probability >= cfg.obvious_policy:
        return True
    if (
        not board.move_stack
        or not board.is_capture(move)
        or move.to_square != board.peek().to_square
    ):
        return False
    parent = board.copy(stack=1)
    last = parent.pop()
    return parent.is_capture(last)


def sample_think_time(
    cfg: TimingConfig,
    elo: int,
    complexity: float,
    *,
    forced: bool = False,
    clock_ms: int | None = None,
    initial_ms: int | None = None,
    increment_ms: int = 0,
    time_factor: float = 1.0,
    previous: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Sample seconds. Sigman et al. (2010), Fig. 2 motivates entropy and clock effects."""
    if not cfg.enabled:
        return 0.0
    rng = rng or random
    pressure = cfg.pressure(clock_ms, initial_ms)
    center = cfg.median(elo) * math.exp(cfg.entropy_slope * (complexity - cfg.entropy_center))
    if forced:
        center = cfg.forced_move_max_sec / 2
    jitter = max(-cfg.jitter_sec, min(cfg.jitter_sec, rng.gauss(0, cfg.jitter_sec / 2)))
    raw = rng.lognormvariate(math.log(center), cfg.sigma * math.sqrt(pressure)) + jitter
    target = max(cfg.minimum_sec, raw) * cfg.speed * time_factor * pressure
    cap = cfg.forced_move_max_sec if forced else math.inf
    if clock_ms is not None:
        seconds = clock_ms / 1000
        cap = min(
            cap,
            max(0.0, seconds - cfg.reserve_sec),
            seconds * cfg.clock_share + cfg.increment_share * increment_ms / 1000,
        )
    if target >= cap or target < cfg.minimum_sec or target == previous:
        target = min(cap, max(cfg.minimum_sec, target)) * rng.uniform(cfg.cap_floor, 1.0)
    return math.nextafter(target, 0.0) if target == previous else target


def wait_for_move(seconds: float, cancel: threading.Event, slice_sec: float) -> bool:
    """Return false if cancellation interrupts the remaining delay."""
    deadline = time.monotonic() + seconds
    while not cancel.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            return True
        cancel.wait(min(left, slice_sec))
    return False


DEFAULTS = {
    "book": [0.2, 0.8],
    "forced": [0.1, 0.5],
    "obvious": [0.2, 1.0],
    "follow_up": [0.3, 1.2],
    "normal": [1.0, 4.0],
    "hard_quick": [0.8, 2.5],
    "hard": [3.0, 9.0],
    "long_think": [10.0, 25.0],
    "hard_quick_chance": 0.35,
    "long_think_chance": 0.2,
}


def legacy_seconds(
    clock_ms, inc_ms, ply, top_prob, legal_moves, from_book, cfg, rng=random, board=None, move=None
):
    if not cfg.get("enabled", True):
        return 0.0
    c = {**DEFAULTS, **cfg}
    recapture = follow_up = False
    if board is not None and move is not None and board.move_stack:
        last_opp = board.move_stack[-1]
        recapture = board.is_capture(move) and move.to_square == last_opp.to_square
        if len(board.move_stack) >= 2:
            follow_up = move.from_square == board.move_stack[-2].to_square  # same piece again

    if from_book:
        t = rng.uniform(*c["book"])
    elif legal_moves == 1 or top_prob >= 0.95:
        t = rng.uniform(*c["forced"])
    elif recapture or top_prob >= 0.8:
        t = rng.uniform(*c["obvious"])
    elif top_prob >= 0.45:
        t = rng.uniform(*c["normal"])
    else:  # hard: inconsistent on purpose
        r = rng.random()
        if r < c["hard_quick_chance"]:
            t = rng.uniform(*c["hard_quick"])
        elif r < c["hard_quick_chance"] + c["long_think_chance"] and ply > 12:
            t = rng.uniform(*c["long_think"])
        else:
            t = rng.uniform(*c["hard"])
    if follow_up and not from_book:
        t = min(t * 0.5, rng.uniform(*c["follow_up"]) + 0.5)  # continuing with the same piece
    t *= float(c.get("speed", 1.0)) * rng.lognormvariate(0, 0.25)

    if clock_ms is not None:  # safety net only: never lose on time
        clock, inc = clock_ms / 1000, (inc_ms or 0) / 1000
        if clock < 30:
            t = min(t, rng.uniform(0.3, 1.2) + inc * 0.5)
        if clock < 10:
            t = min(t, rng.uniform(0.15, 0.5))
        t = min(t, clock * 0.12 + inc * 0.5)
    return max(0.1, t)


def think_seconds(
    clock_ms, inc_ms, ply, top_prob, legal_moves, from_book, cfg, rng=random, board=None, move=None
):
    """Compatibility adapter for callers that only expose the top probability."""
    timing = TimingConfig.load(cfg)
    forced = from_book or legal_moves == 1 or top_prob >= timing.obvious_policy
    if board is not None and move is not None:
        forced |= is_forced(board, move, top_prob, timing)
    return sample_think_time(
        timing,
        1500,
        1 - top_prob,
        forced=forced,
        clock_ms=clock_ms,
        increment_ms=inc_ms or 0,
        rng=rng,
    )
