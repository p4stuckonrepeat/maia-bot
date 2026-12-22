"""Research behavior for the HTTP API. Parameters are hypotheses in docs/human-play.md."""

import math
import random
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from threading import RLock

import chess
import yaml

from bot.memory import LineMemory, MemoryConfig
from bot.quality import QualityConfig
from bot.session import Session, SessionConfig
from bot.style_memory import StyleMemory
from bot.timing import TimingConfig

from .dsc_personality import load_opening_book

TIMING = TimingConfig()
QUALITY = QualityConfig()
LOCK = RLock()
SITTINGS = OrderedDict()
LIMIT = 8192


@dataclass
class Game:
    lines: dict = field(default_factory=dict)
    records: dict = field(default_factory=dict)
    lock: RLock = field(default_factory=RLock)
    last_guard: dict = field(default_factory=dict)
    initial_ms: int | None = None
    pause: float = 0.0
    ready_at: float = 0.0
    guard_decisions: dict = field(default_factory=dict)
    times: dict = field(default_factory=dict)


@dataclass
class Sitting:
    session: Session
    styles: dict[str, StyleMemory] = field(default_factory=dict)
    reported: set = field(default_factory=set)
    games: dict = field(default_factory=dict)


@lru_cache(maxsize=2)
def profile_config(profile: str) -> dict:
    name = "hikaru" if profile == "hiraku" else profile
    return yaml.safe_load(
        (Path(__file__).resolve().parents[1] / f"config-{name}.yml").read_text()
    )


def memory_for(
    req, sitting: Sitting, game: Game, board: chess.Board
) -> tuple[LineMemory, StyleMemory]:
    """The client may report the preceding result on the next game, once."""
    profile = req.personality
    cfg = profile_config(profile)
    with LOCK:
        if profile not in sitting.styles:
            sitting.styles[profile] = StyleMemory.start(
                cfg,
                load_opening_book(profile),
                random.Random(f"{req.session_id}:{profile}"),
            )
        style = sitting.styles[profile]
        token = (profile, req.session_game_number)
        if req.previous_game_result and token not in sitting.reported:
            style.apply_game_result(req.previous_game_result)
            sitting.reported.add(token)
        key = profile, board.turn
        if key not in game.lines:
            game.lines[key] = LineMemory(config=MemoryConfig(**cfg["memory"]))
        return game.lines[key], style


def behavior(req):
    """Stable sitting draw and bounded game count using explicit caller identity."""
    if req.session_id is None or req.session_game_number is None:
        return None, None, 0
    key = str(req.session_id)
    with LOCK:
        sitting = SITTINGS.get(key)
        if sitting is None:
            sitting = Sitting(
                Session.draw(SessionConfig(), random.Random("dsc-sitting:" + key))
            )
            SITTINGS[key] = sitting
            if len(SITTINGS) > LIMIT:
                SITTINGS.popitem(last=False)
        SITTINGS.move_to_end(key)
        number = req.session_game_number
        if number not in sitting.games and len(sitting.games) >= sitting.session.limit:
            return sitting, None, 0
        game = sitting.games.get(number)
        if game is None:
            pause = (
                random.Random(f"dsc-pause:{key}:{number}").uniform(
                    *sitting.session.config.pause_seconds
                )
                if sitting.games
                else 0.0
            )
            game = Game(pause=pause, ready_at=time.monotonic() + pause)
            sitting.games[number] = game
        game.initial_ms = req.initial_clock_ms or game.initial_ms or req.clock_ms
        progress = min(
            1.0, (len(sitting.games) - 1) / max(1, sitting.session.limit - 1)
        )
        offset = sitting.session.config.elo_offsets[sitting.session.category] - round(
            sitting.session.fatigue * progress
        )
        return sitting, game, offset


def guard(board, selected, scores, priors, game, quality=None):
    """Reuse the guard decision on retries."""
    key = (board.fen(), selected.uci())
    if key not in game.guard_decisions:
        game.guard_decisions[key] = _guard(board, selected, scores, priors, game, quality or QUALITY)
    return game.guard_decisions[key]


def _guard(board, selected, scores, priors, game, quality):
    """Permit normal errors. Override only a large loss to a probable alternative."""
    if not scores or selected.uci() not in scores:
        return selected, False
    side = board.turn
    last = game.last_guard.get(side)
    if last is not None and board.fullmove_number - last <= quality.cooldown_moves:
        return selected, False
    if max(scores.values()) < quality.skip_when_eval_below:
        return selected, False
    choices = [
        u for u in scores if math.exp(priors[u]) >= quality.min_alternative_policy
    ]
    if not choices:
        return selected, False
    best = max(choices, key=scores.get)
    if scores[best] - scores[selected.uci()] <= quality.max_loss_cp:
        return selected, False
    game.last_guard[side] = board.fullmove_number
    return chess.Move.from_uci(best), True
