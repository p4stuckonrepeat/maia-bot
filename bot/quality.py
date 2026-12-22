"""One quality intervention policy shared by all BOT profiles."""

from dataclasses import dataclass

import chess


@dataclass(frozen=True)
class QualityConfig:
    enabled: bool = True
    max_loss_cp: int = 250
    min_alternative_policy: float = 0.15
    skip_when_eval_below: int = -300
    cooldown_moves: int = 5
    depth: int = 12
    min_clock_seconds: int = 15

    def __post_init__(self) -> None:
        if not (
            0 <= self.min_alternative_policy <= 1
            and self.depth > 0
            and self.cooldown_moves >= 0
            and self.max_loss_cp >= 0
        ):
            raise ValueError("Invalid quality filter configuration")


@dataclass
class QualityState:
    """Track only successful interventions, separately per game and color."""

    last_intervention: int | None = None

    def apply(
        self, guard, board: chess.Board, move: chess.Move, top: list[dict], cfg: QualityConfig
    ) -> tuple[chess.Move, str | None]:
        if not cfg.enabled or (
            self.last_intervention is not None
            and board.fullmove_number - self.last_intervention <= cfg.cooldown_moves
        ):
            return move, None
        alternatives = [
            c for c in top if c["move"] != move and c["policy"] >= cfg.min_alternative_policy
        ]
        if not alternatives:
            return move, None
        with guard.lock:
            if guard.score(board, board.turn, cfg.depth) < cfg.skip_when_eval_below:
                return move, None
            chosen = guard.after(board, move, board.turn, cfg.depth)
            value, best = max(
                (
                    (guard.after(board, c["move"], board.turn, cfg.depth), c["move"])
                    for c in alternatives
                ),
                key=lambda pair: pair[0],
            )
        if value - chosen <= cfg.max_loss_cp:
            return move, None
        self.last_intervention = board.fullmove_number
        return best, f"vetoed {move.uci()} for {best.uci()} ({value - chosen} cp)"
