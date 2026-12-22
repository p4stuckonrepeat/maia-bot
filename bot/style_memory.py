"""Session-local style and recorded opening lines."""

from __future__ import annotations

import random
from dataclasses import dataclass, field

import chess

TAGS = ("aggression", "structure", "technique")
COLORS = ("white", "black")
MIN_PLIES, MAX_PLIES = 5, 10  # Existing ChessDS book horizon.
LINE_ATTEMPTS = 64


@dataclass(frozen=True)
class StyleConfig:
    repertoire_per_color: int = 2
    mood_drift_step: float = 0.02
    mood_drift_cap: float = 0.10
    plan_coherence_weight: float = 0.05
    repetition_penalty: float = 0.30
    band_weights: dict[int, tuple[float, float]] = field(default_factory=dict)

    def weights_for(self, elo: int | None) -> tuple[float, float]:
        """Resolve per decision without changing shared sitting state."""
        if elo is None or not self.band_weights:
            return self.plan_coherence_weight, self.repetition_penalty
        anchor = min(self.band_weights, key=lambda rating: abs(rating - elo))
        coherence, penalty = self.band_weights[anchor]
        return coherence, penalty

    def __post_init__(self) -> None:
        if (
            any(len(pair) != 2 or min(pair) < 0 for pair in self.band_weights.values())
            or self.repertoire_per_color < 1
            or min(
                self.mood_drift_step,
                self.mood_drift_cap,
                self.plan_coherence_weight,
                self.repetition_penalty,
            )
            < 0
        ):
            raise ValueError("Invalid style memory settings")


@dataclass(frozen=True)
class Opening:
    color: str
    name: str
    rows: tuple[tuple[int, str, str], ...] = ()


def sample_line(book: dict, rng: random.Random) -> tuple:
    """Follow weighted archive edges, including the opponent's recorded replies."""
    board = chess.Board()
    rows = []
    for ply in range(rng.randint(MIN_PLIES, MAX_PLIES)):
        key = board.fen().rsplit(" ", 2)[0]
        counts = book[COLORS[ply % 2]].get(key, {})
        moves = [
            u
            for u in counts
            if counts[u] > 0 and board.is_legal(chess.Move.from_uci(u))
        ]
        if not moves:
            break
        move = rng.choices(moves, [counts[u] for u in moves])[0]
        rows.append((ply, key, move))
        board.push_uci(move)
    return tuple(rows)


@dataclass
class StyleMemory:
    """Construct once per sitting and personality. Never share mood across sessions."""

    aggression: float = 0.5
    structure: float = 0.5
    technique: float = 0.5
    repertoire: list[Opening] = field(default_factory=list)
    mood_delta: float = 0.0
    config: StyleConfig = field(default_factory=StyleConfig)

    def __post_init__(self) -> None:
        if not all(0 <= getattr(self, tag) <= 1 for tag in TAGS):
            raise ValueError("Style weights must be in [0, 1]")

    @classmethod
    def start(cls, cfg: dict, book: dict, rng: random.Random) -> StyleMemory:
        weights = cfg.get("style", {}).get("weights", {})
        obj = cls(**weights, config=StyleConfig(**cfg.get("style_memory", {})))
        for side in COLORS:
            count = obj.config.repertoire_per_color
            if side in book:
                lines = set()
                for _ in range(LINE_ATTEMPTS):
                    rows = sample_line(book, rng)
                    # A different cutoff on the same opening isn't a new opening.
                    prefix = rows[:MIN_PLIES]
                    if len(prefix) < MIN_PLIES or prefix in lines:
                        continue
                    lines.add(prefix)
                    obj.repertoire.append(
                        Opening(side, " ".join(r[2] for r in rows), rows)
                    )
                    if len(lines) == count:
                        break
            else:
                names = [name for name, data in book.items() if data["color"] == side]
                preferences = cfg.get("openings", {}).get(side, {})
                for _ in range(min(count, len(names))):
                    weights = [preferences.get(n, {}).get("weight", 100) for n in names]
                    name = rng.choices(names, weights if any(weights) else None)[0]
                    obj.repertoire.append(Opening(side, name))
                    names.remove(name)
        return obj

    def apply_game_result(self, result: str) -> None:
        step = {"win": 1, "loss": -1, "draw": 0}[result] * self.config.mood_drift_step
        cap = self.config.mood_drift_cap
        self.mood_delta = max(-cap, min(cap, self.mood_delta + step))

    def current_style(self) -> dict[str, float]:
        return {k: min(1.0, max(0.0, getattr(self, k) + self.mood_delta)) for k in TAGS}

    def choices(self, color: chess.Color) -> list[Opening]:
        return [
            o for o in self.repertoire if o.color == ("white" if color else "black")
        ]
