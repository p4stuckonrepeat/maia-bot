"""Rating-conditioned errors among legal, uncorrected Maia policy candidates."""

from __future__ import annotations

import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import chess

# Same threshold as the independent paired audit. The 80–149 cp tail is
# eligible when there is no candidate in the audit's blunder class.
BLUNDER_CP = 150


@dataclass(frozen=True)
class BlunderConfig:
    """Experimental schedule supplied for the trainer, not a population fit."""

    elo: int
    cp_loss_min: int = 80
    cp_loss_max: int = 300
    nodes: int = 5000

    def __post_init__(self) -> None:
        if not 0 < self.cp_loss_min <= self.cp_loss_max or self.nodes < 1:
            raise ValueError("Invalid blunder window or depth")

    @property
    def rate(self) -> float:
        return max(0.03, 0.10 - (self.elo - 1500) * 0.00006)


def maybe_blunder(
    board: chess.Board,
    candidates: Sequence[dict],
    cfg: BlunderConfig,
    *,
    rng: random.Random | None = None,
    evaluate: Callable[[chess.Move], int] | None = None,
) -> chess.Move | None:
    """Roll once. Score only on a hit, relative to the most probable legal move.

    Supply mover-perspective eval_cp or a lazy evaluator. Never use WDL as cp.
    """
    rng = rng or random
    if rng.random() >= cfg.rate:
        return None
    legal = [c for c in candidates if c["policy"] > 0 and board.is_legal(c["move"])]
    if len(legal) < 2:
        return None
    best = max(legal, key=lambda c: c["policy"])

    def value(c: dict) -> int | None:
        if c.get("eval_cp") is None and evaluate is not None:
            c["eval_cp"] = evaluate(c["move"])
        return c.get("eval_cp")

    baseline = value(best)
    if baseline is None:
        return None
    fallback = None
    # Prefer the highest-policy qualifying error. Early exit keeps most
    # successful rolls from requiring a full-position MultiPV search.
    for candidate in sorted(legal, key=lambda c: -c["policy"]):
        if candidate is best:
            continue
        cp = value(candidate)
        if cp is None:
            continue
        loss = baseline - cp
        if cfg.cp_loss_min <= loss <= cfg.cp_loss_max:
            if loss >= BLUNDER_CP:
                return candidate["move"]
            if fallback is None:
                fallback = candidate["move"]
    return fallback
