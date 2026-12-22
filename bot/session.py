"""One sitting per BOT workflow. Call admission and completion under Bot.lock."""

from __future__ import annotations

import random
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class SessionConfig:
    """Experimental priors, not population estimates."""

    min_games: int = 5
    max_games: int = 15
    pause_seconds: tuple[float, float] = (5, 40)
    probabilities: tuple[float, ...] = (0.80, 0.15, 0.05)
    elo_offsets: tuple[int, ...] = (0, -40, -100)
    time_factors: tuple[float, ...] = (1.0, 0.95, 0.85)
    fatigue_elo: tuple[int, int] = (10, 15)
    resign_threshold_cp: int | None = None

    @classmethod
    def load(cls, values: Mapping) -> SessionConfig:
        cfg = cls(**{k: values[k] for k in cls.__annotations__ if k in values})
        if not (
            1 <= cfg.min_games <= cfg.max_games
            and 0 <= cfg.pause_seconds[0] <= cfg.pause_seconds[1]
            and len(cfg.probabilities) == len(cfg.elo_offsets) == len(cfg.time_factors)
            and len(cfg.probabilities) > 0
            and sum(cfg.probabilities) > 0
            and 0 <= cfg.fatigue_elo[0] <= cfg.fatigue_elo[1]
            and min(cfg.probabilities) >= 0
            and min(cfg.time_factors) > 0
        ):
            raise ValueError("Invalid session limits or modifiers")
        return cfg


@dataclass
class Session:
    config: SessionConfig
    limit: int
    category: int
    fatigue: int
    completed: int = 0
    resume_at: float = 0.0

    @classmethod
    def draw(cls, cfg: SessionConfig, rng: random.Random) -> Session:
        category = rng.choices(range(len(cfg.probabilities)), cfg.probabilities)[0]
        return cls(
            cfg, rng.randint(cfg.min_games, cfg.max_games), category, rng.randint(*cfg.fatigue_elo)
        )

    @property
    def time_factor(self) -> float:
        return self.config.time_factors[self.category]

    @property
    def elo_offset(self) -> int:
        progress = min(1.0, self.completed / max(1, self.limit - 1))
        return self.config.elo_offsets[self.category] - round(self.fatigue * progress)

    def available(self, now: float, reserved: int = 0) -> bool:
        return self.completed + reserved < self.limit and now >= self.resume_at

    def finish(self, now: float, rng: random.Random) -> None:
        self.completed += 1
        self.resume_at = now + rng.uniform(*self.config.pause_seconds)
