"""Siby-style Alter Ego practice presets using Gaby and Toby."""
from concurrent.futures import Future, TimeoutError as FutureTimeout
import json
import logging
from pathlib import Path
import random
import os
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack

import chess
from fastapi import HTTPException, Response

from bot.timing import think_seconds
from .history import connect_turns
from . import chrome_openings, extension_intent, extension_play, prepared, toby_style
from .practice_http import Request, TARGETS

BULLET_REVISION = 64
TAL_REVISION = 64
PLAYERS = {"tal": "tal", "hiraku": "hikaru"}


def preset(req: Request) -> bool:
    """Keep explicit difficulty and session requests on the calibrated backend."""
    return (req.target_elo == TARGETS[req.personality] and req.strength_mode is None
            and req.account_rating is None and req.session_id is None)


def chrome_policy(req: Request) -> bool:
    return (req.extension_policy == extension_intent.VERSION and req.instant_book
            and req.observed_positions is not None and req.side in ("w", "b")
            and req.time_control in ("bullet", "rapid") and preset(req))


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
    """Bound concurrent work to six positions and coalesce exact retries."""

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


def book_key(board):
    return " ".join(board.fen().split()[:4])


def repertoire(profile, board):
    """Siby stays out of book after the first missing own turn."""
    if board.ply() >= 40:
        return None
    book = profile["book"]
    if board.move_stack:
        replay = board.root()
        for move in board.move_stack:
            if replay.turn == board.turn and book_key(replay) not in book:
                return None
            replay.push(move)
    return book.get(book_key(board))


def opening_weights(board, moves, choices, previous=None):
    """Broaden the opening, rotating only among recorded, credible options."""
    weights = [choices.get(move.uci(), 0.) for move in moves]
    if board.ply() >= 8:
        return weights
    power = .60 if board.ply() < 4 else .80
    # Keep very rare sidelines at their original relative weight.
    peak = max(weights)
    # Do not rotate out a check evasion or a natural tactical recapture.
    if not peak or board.is_check() or board.is_capture(moves[weights.index(peak)]):
        return weights
    regular = [i for i, w in enumerate(weights) if w >= .05 * peak]
    for i in regular:
        weights[i] = peak * (weights[i] / peak) ** power
    if previous and len(regular) > 1:
        # A soft novelty preference keeps every historical move possible.
        for i in regular:
            if moves[i].uci() == previous:
                weights[i] *= .8
    return weights


class Players:
    """Gaby Prime opening frequencies followed by Toby 2.1 with player-specific residuals."""

    def __init__(self, resources: ExitStack):
        from .toby import Toby
        self.turns = RecentTurns()
        self.profiles = json.loads(Path(__file__).with_name("alter_egos.json").read_text())
        self.chrome_tal = chrome_openings.load_tal(self.profiles["tal"])
        self.chrome_hikaru = chrome_openings.load_hikaru(self.profiles["hikaru"])
        self.heads = toby_style.load_heads()
        self.directory = os.environ["TOBY_DIR"]
        self.toby = Toby(self.directory)
        self.worker = threading.Lock()
        self.bullet = BulletRequests()
        self.live_guard = threading.Lock()
        self.live_requests = 0
        self.stopping = threading.Event()
        self.monitor = threading.Thread(target=self._watch, daemon=True, name="toby-watch")
        self.monitor.start()
        resources.callback(self.close)

    def close(self):
        self.stopping.set()
        self.monitor.join()
        self.toby.close()

    def _watch(self):
        from .toby import Toby
        while not self.stopping.wait(1):
            if self.toby.available():
                continue
            with self.worker:
                if self.stopping.is_set() or self.toby.available():
                    continue
                self.toby.close()
                try:
                    self.toby = Toby(self.directory)
                except (OSError, RuntimeError, TimeoutError):
                    logging.getLogger("uvicorn.error").error("Toby restart failed")
                else:
                    logging.getLogger("uvicorn.error").info("Toby recovered")
                    continue
            self.stopping.wait(10)

    def pick(self, profile, board, *, request_key=None, **options):
        # No distribution to estimate. Don't queue a forced evasion behind
        # an unrelated inference, even under saturation.
        legal = iter(board.legal_moves)
        first = next(legal, None)
        if first is not None and next(legal, None) is None:
            seconds = options.get('clock')
            return first, dict(known=0, think=min(.1, max(0., seconds)/25) if seconds is not None else .1,
                               pace=None, toby_used=False, forced=True, adapter=None)
        def choose():
            return self._choose(profile, board, **options)
        if profile == "hiraku":
            return self.bullet.run(request_key if request_key is not None else object(), choose)
        return choose()

    def opening_selection(self, profile, board, moves, *, base, control, increment=0,
                          previous=None, extension=False, practice=False):
        """One shared actual/conditional book selection. No model call."""
        data = self.profiles[PLAYERS[profile]]
        if chrome_openings.enabled(profile, control, base, increment, extension=extension, practice=practice):
            selected = (chrome_openings.select_tal(data, self.chrome_tal, board, moves, previous)
                        if profile == "tal" else
                        chrome_openings.select_hikaru(data, self.chrome_hikaru, board, moves, previous))
            if selected is not None:
                return selected
        entry = repertoire(data, board)
        if entry:
            return entry[0], opening_weights(board, moves, entry[1], previous)
        return None

    def _distribution(self, profile, board, *, clock=None, base=None, opponent_clock=None,
                      control=None, increment=0, speculative=False, previous=None, extension=False, practice=False):
        observed_clock = clock
        data = self.profiles[PLAYERS[profile]]
        control = control or ("rapid" if profile == "tal" else "bullet")
        base = base or (60 if control == "bullet" else 600)
        moves = list(board.legal_moves)
        if not moves:
            raise HTTPException(422, "Finished position")
        entry = self.opening_selection(profile, board, moves, base=base, control=control,
            increment=increment, previous=previous, extension=extension, practice=practice)
        if entry:
            count, weights = entry
            if not any(weights):
                raise HTTPException(503, "Invalid repertoire entry")
        else:
            count = 0
            # Fill gaps only for model conditioning. The real clock still controls
            # pacing, prep eligibility, confidence thresholds and request identity.
            if (profile == "hiraku" or extension) and control == "bullet" and base == 60 and not increment:
                clock, opponent_clock = extension_play.bullet_clocks(board.ply(), clock, opponent_clock)
            # A planner only gets idle capacity. Once a live turn queues,
            # another speculative step must yield, including for Tal Rapid.
            with self.live_guard:
                if speculative:
                    if self.live_requests or not self.worker.acquire(blocking=False):
                        raise player_busy()
                else:
                    self.live_requests += 1
            try:
                if not speculative and not self.worker.acquire(timeout=2.):
                    raise player_busy()
                try:
                    policy = self.toby.predict(board, moves, base, clock, opponent_clock, timeout=1.8,
                                               rating=data["rating"], control=control, increment=increment)
                finally:
                    self.worker.release()
            finally:
                if not speculative:
                    with self.live_guard:
                        self.live_requests -= 1
            if policy is None:
                raise HTTPException(503, "Toby prediction unavailable")
            # Tal's archive lacks reliable clock labels; Hikaru's learned clock
            # feature was trained on Bullet. Keep the model's 1+0 fallback for
            # conditioning, but only real observed clocks drive play heuristics.
            style_clock = clock if profile == "hiraku" and control == "bullet" else None
            weights = toby_style.weights(board, moves, policy, style_clock, control, self.heads[PLAYERS[profile]])
            weights = extension_play.adjust(PLAYERS[profile], board, moves, weights, observed_clock,
                                            control=control, extension=extension, practice=practice)
        return moves, weights, count

    def _choose(self, profile, board, *, clock=None, base=None, opponent_clock=None,
                control=None, increment=0, previous=None, extension=False, rng=random, practice=False, **unused):
        moves, weights, count = self._distribution(profile, board, clock=clock, base=base,
            opponent_clock=opponent_clock, control=control, increment=increment, previous=previous,
            extension=extension, practice=practice)
        move = rng.choices(moves, weights=weights)[0]
        think = rng.uniform(.6, 2.) if count else 0.
        if profile == 'hiraku' and control in (None, 'bullet'):
            # Total board time includes inference. No wait is added to /move.
            exchange = (board.move_stack and move.to_square == board.peek().to_square
                        and board.is_capture(move))
            routine = len(moves) == 1 or exchange or (board.occupied.bit_count() <= 10
                      and board.piece_type_at(move.from_square) == chess.PAWN)
            median = .3 if count else .4 if routine else .7
            uncertainty = 1. - max(weights) / sum(weights)
            budget = median * (.65 + uncertainty)
            think = min(budget, max(0., clock if clock is not None else 60.) / 25)
        elif profile == "tal" and control in (None, "rapid") and not count and clock is not None:
            # The hosted board used to play every off-book Tal move on receipt.
            # Budget total turn time only when a real clock is available.
            think = min(12., think_seconds(round(clock*1000), round(increment*1000), board.ply(),
                                          max(weights)/sum(weights), len(moves), False, {},
                                          board=board, move=move))
        adapted = not count and board.ply() >= toby_style.START_PLY and len(moves) > 1
        return move, dict(known=count, think=think, pace=None, toby_used=not count,
                          adapter=toby_style.VERSION if adapted else None)

    def plan_reply(self, profile, board, clock, base, opponent_clock, recent=None):
        """One projected turn. Use the same weighted choice as an ordinary move."""
        if self.bullet.busy.is_set() or board.is_game_over(claim_draw=True):
            return None
        board = opening_history(board)
        predicted = prepared.anticipate(board, clock)
        if not predicted:
            entry = repertoire(self.profiles[PLAYERS[profile]], board)
            if entry:
                choices = entry[1]
                move = max(board.legal_moves, key=lambda m: choices.get(m.uci(), 0))
                if choices.get(move.uci(), 0) >= .2 * sum(choices.values()):
                    predicted = move, "opening"
            if not predicted:
                predicted = prepared.tactical_trigger(board)
        if not predicted:
            return None
        trigger, reason = predicted
        projected = board.copy()
        projected.push(trigger)
        if projected.is_game_over(claim_draw=True):
            return None
        if projected.legal_moves.count() == 1:
            reply = next(iter(projected.legal_moves))
        else:
            try:
                moves, weights, _ = self._distribution(profile, projected, clock=clock, base=base,
                    opponent_clock=opponent_clock, speculative=True, previous=(recent or {}).get(trigger.uci()))
            except HTTPException:
                return None
            reply = random.choices(moves, weights=weights)[0]
        return prepared.Plan(trigger.uci(), projected.fen(), reply.uci(), reason)

    def prepare(self, board, clock, base=60, opponent_clock=None, increment=0, *, opponent=False):
        """Background work must never queue behind an active turn."""
        if self.bullet.busy.is_set():
            return None
        predicted = prepared.anticipate(board, clock)
        if not predicted:
            return None
        trigger, kind = predicted
        if opponent:
            # Reserve most speculative work for exchanges and clock pressure.
            rate = .85 if clock is not None and clock <= 5 else .6 if kind == 'exchange' else .4
            if random.random() > rate:
                return None
        projected = board.copy()
        projected.push(trigger)
        if projected.is_game_over(claim_draw=True):
            return None
        legal = list(projected.legal_moves)
        if len(legal) == 1:
            return prepared.verify(projected, trigger, kind, legal[0], 1., clock)
        # No possible reply of the intended kind? Avoid a speculative model call.
        if kind == 'exchange' and not any(m.to_square == trigger.to_square and projected.is_capture(m)
                                          for m in legal):
            return None
        try:
            moves, weights, _ = self._distribution('hiraku', projected, clock=clock, base=base,
                opponent_clock=opponent_clock, increment=increment, speculative=True)
        except HTTPException:
            return None
        idx = max(range(len(weights)), key=weights.__getitem__)
        return prepared.verify(projected, trigger, kind, moves[idx], weights[idx]/sum(weights), clock)

    def reply(self, req: Request, board: chess.Board, response: Response,
              revision: str, control: str) -> dict:
        start = time.monotonic()
        base = req.initial_clock_ms / 1000 if req.initial_clock_ms else (60 if control == "bullet" else 600)
        clock = None if req.clock_ms is None else req.clock_ms / 1000
        other = None if req.opponent_clock_ms is None else req.opponent_clock_ms / 1000
        previous = req.opening_recent.get("now")
        extension = chrome_policy(req)
        key = (board.root().fen(), tuple(board.move_stack), board.fen(), previous, base, clock, other, control)
        if extension:
            key = (extension_intent.VERSION, *key)
        move, info = self.pick(req.personality, board, request_key=key, clock=clock, base=base,
                               opponent_clock=other, control=control, previous=previous, extension=extension)
        elapsed = round((time.monotonic() - start) * 1000)
        name = PLAYERS[req.personality]
        data = self.profiles[name]
        gameplay = (extension_play.TAL_RAPID_VERSION if name == "tal" and control == "rapid"
                    else extension_play.VERSION)
        if extension:
            gameplay = extension_intent.VERSION
            response.headers["X-Chrome-Style"] = str(extension_intent.STYLE_REVISION)
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": "alter-ego-v1",
                                 "X-Compute-Ms": str(elapsed)})
        return dict(uci=move.uci(), candidates=[move.uci()], personality=req.personality,
                    player=name, backend_model="toby-2.1", backend_selector="alter-ego-v1",
                    year=data["year"], rating=data["rating"], bullet_revision=BULLET_REVISION,
                    toby_used=info["toby_used"], adapter=info["adapter"], policy_family="alter-ego-prime",
                    gameplay=gameplay if info["toby_used"] else None,
                    src="forced" if info.get("forced") else "toby" if info["toby_used"] else "gaby",
                    forced=info.get("forced", False), model="toby-2.1",
                    selector="alter-ego-v1", style_version=req.style_version,
                    time_control=control, revision=revision, history_plies=len(board.move_stack),
                    response_ms=elapsed, think_ms=elapsed,
                    think_time_ms=0 if control=="bullet" or req.instant_book else round(info["think"]*1000),
                    resign=False, book_count=info["known"], uses_stockfish=False, search_calls=0)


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
        if action not in ("pos", "bot", "prepare") or not isinstance(moves, list) or len(moves) > 600:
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
        if action in ("bot", "prepare") and not board.is_game_over(claim_draw=True):
            profile = {"tal":"tal", "hikaru":"hiraku"}.get(data.get("bot"))
            clock, base, last = data.get("clock"), data.get("base"), data.get("oppLast")
            if not profile or not all(isinstance(v, (int,float)) and 0 <= v <= 86400
                                      for v in (clock, base, last if last is not None else 0)) or not base:
                raise HTTPException(422, "Invalid player or clock")
            inc, other = data.get("increment", 0), data.get("opponentClock")
            if not all(isinstance(v, (int, float)) and 0 <= v <= 86400 for v in (inc, other if other is not None else 0)):
                raise HTTPException(422, "Invalid clock")
            if action == "prepare":
                if profile != "hiraku":
                    raise HTTPException(422, "Hikaru Bullet preset required")
                plan = players.prepare(board, clock, base, other, inc, opponent=True)
                return dict(plan=vars(plan) if plan else None)
            previous = data.get("lastOpening")
            if previous is not None and (not isinstance(previous, str) or len(previous) != 4):
                raise HTTPException(422, "Invalid opening move")
            move, info = players.pick(profile, board, clock=clock, base=base, increment=inc,
                                      opponent_clock=other, previous=previous)
            result["think"] = info["think"] if profile == "hiraku" or base > 120 else 0
            result["pace"] = info["pace"]
            san.append(board.san(move))
            board.push(move)
            # Offer a draw only on a repeated endgame with matching material.
            offer = (board.occupied.bit_count() <= 12 and board.is_repetition(2)
                     and all(len(board.pieces(piece, chess.WHITE)) == len(board.pieces(piece, chess.BLACK))
                             for piece in chess.PIECE_TYPES))
            result.update(move=move.uci(), offer=offer)
            # Avoid a second HTTP call on quiet turns. Recheck on /prepare
            # with the actual current clocks when a trigger is plausible.
            if profile == "hiraku":
                result["can_prepare"] = prepared.anticipate(board, max(0., clock-info["think"])) is not None
        outcome = board.outcome(claim_draw=True)
        if not outcome and action == "pos" and data.get("premoveFor") in ("hikaru", "tal"):
            result["premoves"] = premove_targets(board)
        return dict(**result, fen=board.fen(), turn="w" if board.turn else "b",
                    legal=[m.uci() for m in board.legal_moves], san=san, check=board.is_check(),
                    over=outcome and dict(result=outcome.result(), why=outcome.termination.name.lower().replace("_"," ")))
