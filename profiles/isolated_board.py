"""Private, server-owned 1+0 computer practice board.

No caller position, history, target, side, analysis or move suggestion input.
Only legal human-white moves are admitted into a game created here. The
computer commits its own black reply. No shared /move handler calls.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import random
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import chess
from fastapi import BackgroundTasks, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .practice_http import move_key

LOG = logging.getLogger(__name__)
CLOCK_MS = 60_000
MAX_SESSIONS = 16
IDLE_TTL = 15 * 60
ABSOLUTE_TTL = 30 * 60
MAX_PLIES = 300
START_INTERVAL = 0.75
TURN_INTERVAL = 0.35
RESET_INTERVAL = 0.75
STATE_INTERVAL = 0.05
MAX_BODY = 1024
SESSION_PATTERN = r"^[A-Za-z0-9_-]{32}$"
NO_CACHE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


class PracticeBusy(Exception):
    """The shared model is occupied. No practice move has been committed."""


class PracticeUnavailable(Exception):
    """Internal selection failure. No practice move has been committed."""


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SessionRequest(StartRequest):
    session_id: str = Field(pattern=SESSION_PATTERN)


class RevisionRequest(SessionRequest):
    revision: int = Field(ge=0, le=2**31 - 1)


class HumanMoveRequest(RevisionRequest):
    move: str = Field(pattern=r"^[a-h][1-8][a-h][1-8][qrbn]?$")


@dataclass
class Game:
    session_id: str
    created: float
    last_seen: float
    turn_started: float
    board: chess.Board = field(default_factory=chess.Board)
    revision: int = 0
    white_ms: float = CLOCK_MS
    black_ms: float = CLOCK_MS
    pace: float | None = None
    plan: object | None = None
    result: str | None = None
    termination: str | None = None
    moves: list[str] = field(default_factory=list)
    last_reset: float = float("-inf")
    last_state: float = float("-inf")
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def _outcome(board):
    outcome = board.outcome(claim_draw=True)
    if outcome is not None:
        return outcome.result(), outcome.termination.name.lower().replace("_", " ")
    if len(board.move_stack) >= MAX_PLIES:
        return "1/2-1/2", "practice move limit"
    return None, None


def _busy(message="Practice board busy. Retry the same move."):
    return HTTPException(429, message, headers={"Retry-After": "1"})


class PracticeGames:
    """Bounded in-memory games; all mutations commit under one game lock."""

    def __init__(self, picker, *, now=time.monotonic, timed=False):
        self.timed = timed
        self.picker = picker
        self.now = now
        self.games: dict[str, Game] = {}
        self.registry_lock = threading.Lock()
        self.flight = threading.Lock()
        self.last_start = float("-inf")
        self.next_turn = float("-inf")

    def _prune(self, now):
        # Caller holds registry_lock. Never block on a busy game or remove it
        # while the computer is selecting a reply.
        for sid, game in tuple(self.games.items()):
            if (now - game.last_seen < IDLE_TTL
                    and now - game.created < ABSOLUTE_TTL):
                continue
            if game.lock.acquire(blocking=False):
                try:
                    self.games.pop(sid, None)
                finally:
                    game.lock.release()

    def _lookup(self, sid):
        now = self.now()
        with self.registry_lock:
            self._prune(now)
            game = self.games.get(sid)
            if game is None:
                raise HTTPException(404, "Practice game expired. Start a new game.")
            # Acquire the game before handing it out so an absolute TTL
            # prune cannot orphan it between lookup and lock acquisition.
            if not game.lock.acquire(blocking=False):
                raise _busy()
            game.last_seen = now
            return game

    def _flag_if_needed(self, game, now):
        if game.result is not None or game.board.turn != chess.WHITE:
            return
        if game.white_ms - max(0., now - game.turn_started) * 1000 <= 0:
            game.white_ms = 0.
            if game.board.has_insufficient_material(chess.BLACK):
                game.result, game.termination = "1/2-1/2", "White flag · insufficient mating material"
            else:
                game.result, game.termination = "0-1", "White flag"
            game.revision += 1

    def _snapshot(self, game, now):
        self._flag_if_needed(game, now)
        active = game.result is None
        white = game.white_ms
        if active and game.board.turn == chess.WHITE:
            white -= max(0., now - game.turn_started) * 1000
        # Only the staged board and legal *human* moves are returned.
        # No evaluated options, probabilities, engine scores or board import.
        return {
            "session_id": game.session_id,
            "revision": game.revision,
            "board": {chess.square_name(s): p.symbol()
                      for s, p in game.board.piece_map().items()},
            "turn": "white" if game.board.turn == chess.WHITE else "black",
            "running": "white" if active and game.board.turn == chess.WHITE else None,
            "legal_moves": ([m.uci() for m in game.board.legal_moves]
                            if active and game.board.turn == chess.WHITE else []),
            "last_move": game.board.peek().uci() if game.board.move_stack else None,
            "moves": list(game.moves),
            "white_ms": max(0, int(white)),
            "black_ms": max(0, int(game.black_ms)),
            "result": game.result,
            "termination": game.termination,
            "in_check": game.board.is_check(),
            "control": "1+0",
            "profile": "hiraku",
        }

    def start(self):
        now = self.now()
        with self.registry_lock:
            self._prune(now)
            if now - self.last_start < START_INTERVAL:
                raise _busy("A practice game was just started. Try again.")
            if len(self.games) >= MAX_SESSIONS:
                raise _busy("All practice boards are in use. Try again later.")
            sid = secrets.token_urlsafe(24)
            while sid in self.games:
                sid = secrets.token_urlsafe(24)
            game = Game(sid, now, now, now)
            # Snapshot before making it available to concurrent lookups.
            state = self._snapshot(game, now)
            self.games[sid] = game
            self.last_start = now
            return state

    def state(self, req):
        game = self._lookup(req.session_id)
        try:
            now = self.now()
            if now - game.last_state < STATE_INTERVAL:
                raise _busy("Practice state was just checked. Retry shortly.")
            game.last_state = now
            return self._snapshot(game, now)
        finally:
            game.lock.release()

    def reset(self, req):
        game = self._lookup(req.session_id)
        try:
            now = self.now()
            if req.revision != game.revision:
                raise HTTPException(409, "Practice board changed. Refresh its state.")
            if now - game.last_reset < RESET_INTERVAL:
                raise _busy("Reset was just used. Try again.")
            game.board = chess.Board()
            game.moves.clear()
            game.white_ms = game.black_ms = CLOCK_MS
            game.pace = game.plan = None
            game.result = game.termination = None
            game.turn_started = now
            game.last_reset = now
            game.revision += 1
            return self._snapshot(game, now)
        finally:
            game.lock.release()

    def prepare(self, session_id, revision, prepare):
        # Never hold the game lock during speculative work. A reset or move
        # invalidates this exact revision, even if a position later repeats.
        try:
            game = self._lookup(session_id)
        except HTTPException:
            return
        try:
            if game.revision != revision or game.result:
                return
            board, clock, other = game.board.copy(), game.black_ms/1000, game.white_ms/1000
        finally:
            game.lock.release()
        plan = prepare(board, clock, other)
        if plan and game.lock.acquire(blocking=False):
            try:
                if game.revision == revision and not game.result:
                    game.plan = plan
            finally:
                game.lock.release()

    def move(self, req):
        game = self._lookup(req.session_id)
        flight = False
        try:
            now = self.now()
            self._flag_if_needed(game, now)
            if req.revision != game.revision:
                raise HTTPException(409, "Practice board changed. Refresh its state.")
            if game.result is not None:
                raise HTTPException(409, "Practice game finished.")
            if game.board.turn != chess.WHITE:
                raise HTTPException(409, "It is not your turn.")
            try:
                move = game.board.parse_uci(req.move)
            except ValueError:
                raise HTTPException(422, "Illegal move on this practice board.") from None
            if not game.board.is_legal(move):
                raise HTTPException(422, "Illegal move on this practice board.")

            # Work on an isolated copy. A busy/failed bot reply leaves the
            # original board, revision and clock hand-off intact.
            next_board = game.board.copy()
            notation = [next_board.san(move)]
            next_board.push(move)
            result, termination = _outcome(next_board)
            white = game.white_ms - max(0., now - game.turn_started) * 1000
            black = game.black_ms
            handoff = now
            info = {}
            if result is None:
                anticipated = game.plan.match(next_board) if game.plan else None
                if not anticipated and self.timed:
                    replies = iter(next_board.legal_moves)
                    only = next(replies, None)
                    if only is not None and next(replies, None) is None:
                        anticipated = only
                if not anticipated:
                    # Account for the user's time at request arrival. Pace costly
                    # calls here, outside both clocks, instead of delaying the
                    # browser's submission or returning 429 on a quick reply.
                    if not self.flight.acquire(timeout=TURN_INTERVAL if self.timed else 0):
                        raise _busy()
                    flight = True
                    gap = self.next_turn - self.now()
                    if gap > 0:
                        if not self.timed:
                            raise _busy()
                        time.sleep(gap)
                    self.next_turn = self.now() + TURN_INTERVAL

                # Internal seed depends only on the server-minted game and
                # revision; callers cannot set the seed or positions.
                seed = int.from_bytes(hashlib.sha256(
                    f"{game.session_id}:{game.revision}".encode()).digest(), "big")
                bot_started = self.now()
                try:
                    args = next_board.copy(), random.Random(seed)
                    if anticipated:
                        selected, info = anticipated, dict(think=.1, pace=game.pace)
                    elif self.timed:
                        selected, info = self.picker(
                            *args, base=CLOCK_MS / 1000, clock=black / 1000,
                            opponent_clock=max(0., white / 1000),
                            opp_last=max(0., now - game.turn_started), pace=game.pace)
                    else:
                        selected = self.picker(*args)
                except PracticeBusy:
                    raise _busy() from None
                except PracticeUnavailable:
                    raise HTTPException(503, "Practice opponent unavailable. Retry the same move.") from None
                except Exception:
                    LOG.exception("Isolated practice reply failed")
                    raise HTTPException(503, "Practice opponent unavailable. Retry the same move.") from None
                if not isinstance(selected, chess.Move) or not next_board.is_legal(selected):
                    LOG.error("Isolated practice returned an illegal reply")
                    raise HTTPException(503, "Practice opponent unavailable. Retry the same move.")
                # Other games can run inference while this opponent thinks.
                if flight:
                    self.flight.release()
                    flight = False
                remaining = info.get("think", 0.) - (self.now() - bot_started)
                if remaining > 0:
                    time.sleep(remaining)
                handoff = self.now()
                black -= max(0., handoff - bot_started) * 1000
                if black <= 0:
                    black = 0.
                    if next_board.has_insufficient_material(chess.WHITE):
                        result, termination = "1/2-1/2", "Black flag · insufficient mating material"
                    else:
                        result, termination = "1-0", "Black flag"
                else:
                    notation.append(next_board.san(selected))
                    next_board.push(selected)
                    result, termination = _outcome(next_board)

            # Atomic publication of this complete legal turn (or terminal
            # move/flag). No caller-controlled board is ever stored.
            game.plan = None
            game.pace = info.get("pace")
            game.board = next_board
            game.moves.extend(notation)
            game.white_ms, game.black_ms = max(0., white), max(0., black)
            game.result, game.termination = result, termination
            game.turn_started = handoff
            game.revision += 1
            game.last_seen = handoff
            return self._snapshot(game, handoff)
        finally:
            if flight:
                self.flight.release()
            game.lock.release()


def _same_origin(request):
    if request.headers.get("sec-fetch-site", "").lower() == "cross-site":
        raise HTTPException(403, "Use the practice board on its own site.")
    origin = request.headers.get("origin")
    if origin is None:
        return
    try:
        parts = urlsplit(origin)
    except ValueError:
        raise HTTPException(403, "Invalid practice origin.") from None
    # Fly terminates TLS before the service. Exact browser Host/Origin
    # authority comparison supports its HTTPS URL without trusting a
    # caller-selected forwarded host or broadening existing app CORS.
    if (parts.scheme not in ("http", "https")
            or parts.netloc.lower() != request.headers.get("host", "").lower()
            or parts.path or parts.query or parts.fragment or parts.username is not None):
        raise HTTPException(403, "Use the practice board on its own site.")


async def _payload(request, model):
    _same_origin(request)
    ctype = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if ctype != "application/json":
        raise HTTPException(415, "Practice requests require JSON.")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            if not 0 <= int(length) <= MAX_BODY:
                raise ValueError()
        except ValueError:
            raise HTTPException(413, "Practice request too large.") from None
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "Practice request too large.")
        body.extend(chunk)
    try:
        return model.model_validate_json(body)
    except ValidationError:
        # Never echo caller inputs (which can include sensitive or malicious
        # unexpected fields) back into the response or logs.
        raise HTTPException(422, "Invalid practice request.") from None


def mount_practice_board(service, picker, *, timed=False, prepare=None):
    """Mount only the isolated playable board on an existing FastAPI app."""
    games = PracticeGames(picker, timed=timed)
    service.state.isolated_practice = games
    # The opaque session still authorizes each operation. This public routing
    # hint only keeps a per-process game on the Machine which created it.
    machine = os.getenv("FLY_MACHINE_ID", "")
    fly_hosted = bool(machine or os.getenv("FLY_APP_NAME"))

    @service.get("/practice", include_in_schema=False)
    def practice_page():
        page = Path(__file__).with_name("isolated_board.html").read_text(encoding="utf-8")
        if os.getenv("PRACTICE_PLAYERS") == "1":
            page = page.replace("Hiraku", "Hikaru Nakamura (2015)").replace("Computer practice", "Toby · Alter Ego")
            page = page.replace("the opponent commits its own moves.", "the opponent commits its own moves. "
                                "Based on Gaby © Yosha Iglesias, gaby.tribychess.org · Part B CC BY-NC 4.0.")
        headers = NO_CACHE | {
            "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
        }
        return HTMLResponse(page, headers=headers)

    @service.post("/practice/api/start")
    async def practice_start(request: Request):
        _same_origin(request)
        move_key(request.headers.get("x-move-key"))
        await _payload(request, StartRequest)
        if fly_hosted and not re.fullmatch(r"[0-9a-f]{8,32}", machine):
            raise HTTPException(503, "Practice session routing unavailable.")
        headers = NO_CACHE | ({"X-Practice-Instance": machine} if machine else {})
        return JSONResponse(await run_in_threadpool(games.start), headers=headers)

    @service.post("/practice/api/state")
    async def practice_state(request: Request):
        req = await _payload(request, SessionRequest)
        return JSONResponse(await run_in_threadpool(games.state, req), headers=NO_CACHE)

    @service.post("/practice/api/reset")
    async def practice_reset(request: Request):
        req = await _payload(request, RevisionRequest)
        return JSONResponse(await run_in_threadpool(games.reset, req), headers=NO_CACHE)

    @service.post("/practice/api/move")
    async def practice_move(request: Request, background: BackgroundTasks):
        req = await _payload(request, HumanMoveRequest)
        state = await run_in_threadpool(games.move, req)
        if prepare and not state["result"]:
            background.add_task(games.prepare, req.session_id, state["revision"], prepare)
        return JSONResponse(state, headers=NO_CACHE)

    return games
