"""Adapter for the uploaded Tal and Caruana practice networks."""
from concurrent.futures import Future, TimeoutError as FutureTimeout
from copy import copy, deepcopy
import random
import os
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack

import chess
from fastapi import HTTPException, Response

from .history import connect_turns
from .practice_http import Request, TARGETS

BULLET_REVISION = 39
PLAYERS = {"tal": "tal", "hiraku": "caruana"}


def preset(req: Request) -> bool:
    """Keep explicit difficulty and session requests on the calibrated backend."""
    return (req.target_elo == TARGETS[req.personality] and req.strength_mode is None
            and req.account_rating is None and req.session_id is None)


def opening_history(board: chess.Board) -> chess.Board:
    """Recover a missing opening only when legal replay reproduces the FEN."""
    if board.move_stack:
        return board
    if board.ply() == 1:
        start = chess.Board()
        for move in list(start.legal_moves):
            start.push(move)
            if start.fen() == board.fen():
                return start
            start.pop()
    elif board.ply() == 2:
        return connect_turns(chess.Board(), board)
    return board


class RecentTurns:
    """Bounded, process-local observations for the board-only practice client."""

    CAPACITY = 256
    MAX_AGE = 600

    def __init__(self):
        self.entries = OrderedDict()

    def observe(self, key: tuple, board: chess.Board) -> chess.Board:
        """Called synchronously on the request loop before inference starts."""
        now = time.monotonic()
        while self.entries and now - next(iter(self.entries.values()))[0] > self.MAX_AGE:
            self.entries.popitem(last=False)
        prior = self.entries.pop(key, None)
        if board.ply() in (1, 2):
            board = opening_history(board)
        elif prior and board.ply() > 2:
            last = prior[1]
            board = last if last.fen() == board.fen() else connect_turns(last, board)
        self.entries[key] = (now, board)
        if len(self.entries) > self.CAPACITY:
            self.entries.popitem(last=False)
        return board


def player_busy():
    return HTTPException(429, "Player busy", headers={"Retry-After": "1"})


class BulletRequests:
    """Bound concurrent work to two selections and four waiting positions."""

    def __init__(self):
        self.guard = threading.Lock()
        self.pending = {}
        self.busy = threading.Event()

    def run(self, key, select):
        with self.guard:
            result = self.pending.get(key)
            owner = result is None
            if owner:
                if len(self.pending) >= 6:
                    raise player_busy()
                self.pending[key] = result = Future()
                self.busy.set()
        if not owner:
            try:
                return result.result(timeout=3.8)
            except FutureTimeout:
                raise player_busy() from None
        try:
            value = select()
            result.set_result(value)
            return value
        except Exception as exc:
            result.set_exception(exc)
            raise
        finally:
            with self.guard:
                del self.pending[key]
                if not self.pending:
                    self.busy.clear()


class Players:
    """One warmed, serialized network per player."""

    def __init__(self, resources: ExitStack):
        from src.bot import Bot
        self.turns = RecentTurns()
        self.planning = threading.Lock()
        self.plan_cache = OrderedDict()
        self.available = threading.Condition()
        self.bullet = BulletRequests()
        self.toby = None
        if directory := os.getenv("TOBY_DIR"):
            from .toby import SharedToby, Toby
            self.toby = Toby(directory)
            resources.callback(self.toby.close)
        self.bots = {}
        self.locks = {}
        for profile, name in PLAYERS.items():
            bot = Bot(name, threads=1)
            resources.callback(bot.close)
            if name == "caruana":
                if self.toby:
                    bot.toby = SharedToby(self.toby)
                    resources.callback(bot.toby.close)
                # Both selectors share read-only ONNX weights and one queued
                # Toby worker. Keep draws and mutable opening state separate.
                self.reserve = copy(bot)
                self.reserve.lock = threading.Lock()
                self.reserve.rng = random.Random()
                self.reserve.opening_draws = {}
                self.reserve_lock = threading.Lock()
                resources.callback(self.reserve.close)
            self.bots[profile] = bot
            self.locks[profile] = threading.Lock()
            self.pick(profile, chess.Board())

    def pick(self, profile: str, board: chess.Board, *, request_key=None, **options):
        bullet = profile == "hiraku" and (options.get("control") == "bullet"
                    if options.get("control") else 0 < (options.get("base") or 0) <= 120)
        if not bullet:
            return self._pick(profile, board, .1, options)
        clock = options.get("clock")
        wait = 2.8 if clock is None else min(2.8, max(.05, clock * .10))
        # Isolated games get unique slots. Only identical stateless lookups
        # can join another request, and only until its calculation finishes.
        return self.bullet.run(request_key if request_key is not None else object(),
                               lambda: self._pick(profile, board, wait, options, allow_reserve=True))

    def _pick(self, profile, board, wait, options, *, allow_reserve=False):
        """Replay the supplied legal history before using the player's original selector."""
        from src.bot import History
        history = History(board.root())
        for move in board.move_stack:
            history.push(move)
        lock = self.locks[profile]
        bot = self.bots[profile]
        deadline = time.monotonic() + wait
        first_wait = wait
        if allow_reserve:
            first_wait = 0. if bot.toby is not None else min(.12, wait / 3)
        if not lock.acquire(timeout=first_wait):
            if not allow_reserve:
                raise player_busy()
            # Recheck both slots under the same condition as the release
            # notification. A slow reserve must never strand an idle primary.
            with self.available:
                while not lock.acquire(blocking=False):
                    if self.reserve_lock.acquire(blocking=False):
                        lock = self.reserve_lock
                        bot = self.reserve
                        if bot.toby is None:
                            options = dict(options, compact_review=True)
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise player_busy()
                    self.available.wait(remaining)
        try:
            move, info = bot.choose(history, **options)
            if not board.is_legal(move):
                raise HTTPException(503, "Invalid player response")
            return move, info
        finally:
            with self.available:
                lock.release()
                self.available.notify_all()

    def plans(self, board, depth=1):
        from src.bot import History
        from bullet_search import extend_replies, plan_replies
        # ONNX inference is thread safe. Limit speculation separately so
        # an arriving move request never waits for the prediction lock.
        if self.bullet.busy.is_set() or not self.planning.acquire(blocking=False):
            return []
        try:
            key = (depth, board.root().fen(), tuple(board.move_stack), board.fen())
            if key in self.plan_cache:
                self.plan_cache.move_to_end(key)
                return deepcopy(self.plan_cache[key])
            board = opening_history(board)
            history = History(board.root())
            for move in board.move_stack:
                history.push(move)
            interrupted = False

            def should_yield():
                nonlocal interrupted
                interrupted |= self.bullet.busy.is_set()
                return interrupted

            if should_yield():
                return []
            lines = plan_replies(self.bots["hiraku"], history, should_yield=should_yield)
            if not interrupted and lines:
                extend_replies(history, lines, depth, should_yield)
            if not interrupted:
                self.plan_cache[key] = deepcopy(lines)
                if len(self.plan_cache) > 128:
                    self.plan_cache.popitem(last=False)
            return lines
        finally:
            self.planning.release()

    def reply(self, req: Request, board: chess.Board, response: Response,
              revision: str, control: str) -> dict:
        """The installed userscript strictly checks the legacy src/model pair."""
        start = time.monotonic()
        base = req.initial_clock_ms / 1000 if req.initial_clock_ms else (60 if control == "bullet" else 600)
        clock = base if req.clock_ms is None else req.clock_ms / 1000
        estimate_pressure = (req.clock_ms is None and control == "bullet"
                             and PLAYERS[req.personality] == "caruana")
        key = None
        if control == "bullet" and req.personality == "hiraku":
            key = (board.root().fen(), tuple(board.move_stack), board.fen(), base, clock, estimate_pressure)
        move, info = self.pick(req.personality, board, request_key=key, practice=True, clock=clock,
                               base=base, estimate_pressure=estimate_pressure, control=control)
        elapsed = round((time.monotonic() - start) * 1000)
        instant = control == "bullet" or (req.instant_book and info["known"])
        name = PLAYERS[req.personality]
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": "player-onnx-v1",
                                 "X-Compute-Ms": str(elapsed)})
        return dict(uci=move.uci(), candidates=[move.uci()], personality=req.personality,
                    player=name, backend_model=f"{name}/net.onnx", backend_selector="player-onnx-v1",
                    **({"bullet_revision": BULLET_REVISION, "toby_used": info.get("toby_used", False),
                        "compact_review": info.get("compact_review", False)} if name == "caruana" and control == "bullet" else {}),
                    policy_family="bullet-mlp-v3+v4" if name == "caruana" and control == "bullet" else "lc0",
                    src="chessds", model="dsc-23m", selector="profiles-v2", style_version=req.style_version,
                    time_control=control, revision=revision, history_plies=len(board.move_stack),
                    response_ms=elapsed, think_ms=elapsed, think_time_ms=0 if instant else round(info["think"]*1000),
                    resign=info.get("resign", False), book_count=info["known"],
                    uses_stockfish=False, search_calls=0)


def premove_targets(board):
    """List legal premoves after each possible reply, including recaptures."""
    targets = {}
    for trigger in list(board.legal_moves):
        board.push(trigger)
        try:
            if board.is_game_over():
                continue
            for move in board.legal_moves:
                if move.promotion not in (None, chess.QUEEN):
                    continue
                targets.setdefault(move.uci()[:4], []).append(trigger.uci())
        finally:
            board.pop()
    return targets


def install_board(service, current_players):
    """Serve the practice board through the existing authenticated workers."""
    import chess.svg
    from fastapi import Header
    from fastapi.responses import FileResponse
    from .practice_http import move_key

    @service.get("/players")
    def page():
        return FileResponse("/players/src/board.html", headers={
            "X-Frame-Options": "DENY", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"})

    @service.get("/players/piece/{piece}")
    def image(piece: str):
        if len(piece) != 2 or piece[0] not in 'wb' or piece[1] not in 'PNBRQK':
            raise HTTPException(404)
        symbol = piece[1] if piece[0] == 'w' else piece[1].lower()
        return Response(chess.svg.piece(chess.Piece.from_symbol(symbol)), media_type='image/svg+xml')

    @service.post("/players/api/{action}")
    def play(action: str, data: dict, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        players = current_players()
        if players is None:
            raise HTTPException(503, "Players unavailable")
        if action == "load":
            return {}
        moves = data.get("moves")
        if action not in ("pos", "bot") or not isinstance(moves, list) or len(moves) > 600:
            raise HTTPException(422, "Invalid game")
        board = chess.Board()
        san = []
        for uci in moves:
            try:
                move = board.parse_uci(uci) if isinstance(uci, str) else None
            except ValueError:
                move = None
            if not move:
                raise HTTPException(422, "Illegal move")
            san.append(board.san(move))
            board.push(move)
        result = {}
        if action == "bot" and not board.is_game_over(claim_draw=True):
            profile = {"tal":"tal", "caruana":"hiraku"}.get(data.get("bot"))
            clock, base, last = data.get("clock"), data.get("base"), data.get("oppLast")
            if not profile or not all(isinstance(v, (int,float)) and 0 <= v <= 86400
                                      for v in (clock, base, last if last is not None else 0)) or not base:
                raise HTTPException(422, "Invalid player or clock")
            move, info = players.pick(profile, board, practice=True, clock=clock, base=base, opp_last=last, pace=data.get("pace"), opponent_clock=data.get("opponentClock"))
            result["think"] = info["think"] if profile == "hiraku" or base > 120 else 0
            result["pace"] = info["pace"]
            san.append(board.san(move))
            board.push(move)
            # Offer a draw only on a repeated endgame with matching material.
            offer = (board.occupied.bit_count() <= 12 and board.is_repetition(2)
                     and all(len(board.pieces(piece, chess.WHITE)) == len(board.pieces(piece, chess.BLACK))
                             for piece in chess.PIECE_TYPES))
            result.update(move=move.uci(), offer=offer)
        outcome = board.outcome(claim_draw=True)
        if not outcome and action == "pos" and data.get("premoveFor") == "caruana":
            result["premoves"] = premove_targets(board)
        return dict(**result, fen=board.fen(), turn="w" if board.turn else "b",
                    legal=[m.uci() for m in board.legal_moves], san=san, check=board.is_check(),
                    over=outcome and dict(result=outcome.result(), why=outcome.termination.name.lower().replace("_"," ")))
