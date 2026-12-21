"""Session effects for standalone and Play Bots ChessDS practice only."""
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import UUID

from .dsc_budget import Budget
from .dsc_personality import load_opening_book as _book

_PROFILES = {"tal", "hiraku"}
_GAME_LIMIT = 8192
_GAMES = OrderedDict()
_GAME_LOCK = RLock()
_FORM_LOCK = RLock()


@dataclass(frozen=True)
class SessionEffects:
    game_mode: str = "normal"
    opening_move: str | None = None
    opening_id: str = ""
    opening_plies: int = 0
    opening_exhausted: bool = False
    form_multiplier: float = 1.0
    budget: Budget | None = None


def _digest(*parts):
    return hashlib.sha256("\0".join(str(part) for part in parts).encode()).hexdigest()


def daily_form():
    """Read or atomically persist today's UTC form."""
    path = Path(os.getenv("FORM_FILE", "/tmp/maia-form.json"))
    with _FORM_LOCK:
        today = datetime.now(timezone.utc).date().isoformat()
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
            doc = {}
        value = doc.get(today) if isinstance(doc, dict) else None
        if type(value) in (float, int) and .75 <= value <= 1.35:
            return float(value)
        value = random.SystemRandom().uniform(.75, 1.35)
        tmp = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", prefix=path.name + ".",
                                    suffix=".tmp", dir=path.parent, delete=False) as handle:
                tmp = Path(handle.name)
                json.dump({today: value}, handle, allow_nan=False)
            tmp.replace(path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        return value


def _key(board):
    return board.fen().rsplit(" ", 2)[0]


def _sample(board, profile, seed, stop):
    """Sample legal recorded moves, keyed to actual positions, until a fixed ply."""
    probe = board.copy(stack=False)
    book = _book(profile)
    result = []
    while probe.ply() < stop and not probe.is_game_over():
        ply, key = probe.ply(), _key(probe)
        counts = book["white" if probe.turn else "black"].get(key, {})
        legal = {move.uci(): move for move in probe.legal_moves}
        choices = sorted((uci, n) for uci, n in counts.items()
                         if uci in legal and type(n) is int and n > 0)
        if not choices:
            break
        roll = random.Random(int(_digest("choice-v1", seed, profile, ply, key), 16)).randrange(
            sum(n for _, n in choices)
        )
        for uci, count in choices:
            if roll < count:
                break
            roll -= count
        result.append((ply, key, uci))
        probe.push(legal[uci])
    return tuple(result)


@dataclass
class _Line:
    rows: tuple = ()
    identifier: str = ""
    greatest_ply: int = -1
    exhausted: bool = False

    def choose(self, board, profile, seed, stop):
        ply, key = board.ply(), _key(board)
        if self.exhausted or ply < self.greatest_ply:
            return None
        self.greatest_ply = ply
        if ply >= stop:
            self.exhausted = True
            return None
        for expected, position, uci in self.rows:
            if expected == ply and position == key:
                if any(move.uci() == uci for move in board.legal_moves):
                    return uci
                break
        # Rebranch using the actual position; the fixed cutoff never moves forward.
        rows = _sample(board, profile, seed, stop)
        if not self.rows and ply <= 1 and len(rows) + ply < 5:
            # At the start, try a bounded set of weighted continuations before
            # settling for a truncated archive branch. A later real deviation
            # never rewinds the game or extends its original cutoff.
            for attempt in range(1, 9):
                retry = _sample(board, profile, _digest("opening-retry-v1", seed, attempt), stop)
                if len(retry) > len(rows):
                    rows = retry
                if len(rows) + ply >= 5:
                    break
        if not rows:
            self.exhausted = True
            return None
        self.rows = rows
        self.identifier = _digest("observed-line-v1", *(f"{p}:{f}:{u}" for p, f, u in rows))[:16]
        return rows[0][2]


@dataclass
class _Game:
    mode: str
    seed: str
    stop: int
    lines: dict[str, _Line] = field(default_factory=dict)
    budget: Budget | None = None


def session_effects(board, profile, session_id, session_game_number, tier=None):
    """Never infer a game identity from headers or from a position alone."""
    if profile not in _PROFILES:
        raise ValueError("Expected tal or hiraku")
    if session_id is None or session_game_number is None:
        return SessionEffects()
    if type(session_game_number) is not int or session_game_number < 0:
        raise ValueError("Expected a non-negative game number")
    identity = UUID(str(session_id)), session_game_number
    form = daily_form()
    with _GAME_LOCK:
        game = _GAMES.get(identity)
        if game is None:
            seed = _digest("practice-session-v1", identity[0], identity[1])
            reduced = int(_digest("mode-v1", seed)[:16], 16) < (3 * (1 << 64)) // 10
            stop = 5 + int(_digest("horizon-v1", seed)[:16], 16) % 6
            game = _Game("reduced" if reduced else "normal", seed, stop)
            _GAMES[identity] = game
            if len(_GAMES) > _GAME_LIMIT:
                _GAMES.popitem(last=False)
        else:
            _GAMES.move_to_end(identity)
        if tier and game.budget is None:
            game.budget = Budget.draw(tier, game.seed)
        line = game.lines.setdefault(profile, _Line())
        uci = line.choose(board, profile, game.seed, game.stop)
        return SessionEffects(game.mode, uci, line.identifier, len(line.rows), line.exhausted, form, game.budget if tier else None)
