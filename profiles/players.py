"""Adapter for the uploaded Tal and Caruana practice networks."""
import threading
import time
from contextlib import ExitStack

import chess
from fastapi import HTTPException, Response

from .practice_http import Request, TARGETS

PLAYERS = {"tal": "tal", "hiraku": "caruana"}


def preset(req: Request) -> bool:
    """Keep explicit difficulty and session requests on the calibrated backend."""
    return (req.target_elo == TARGETS[req.personality] and req.strength_mode is None
            and req.account_rating is None and req.session_id is None)


class Players:
    """One warmed network and one serialized UCI worker per player."""

    def __init__(self, resources: ExitStack):
        from src.bot import Bot
        self.bots = {}
        self.locks = {}
        for profile, name in PLAYERS.items():
            bot = Bot(name, threads=1)
            resources.callback(bot.close)
            self.bots[profile] = bot
            self.locks[profile] = threading.Lock()
            self.pick(profile, chess.Board())

    def pick(self, profile: str, board: chess.Board, **options) -> tuple[chess.Move, dict]:
        """Replay the supplied legal history before using the player's original selector."""
        from src.bot import History
        history = History(board.root())
        for move in board.move_stack:
            history.push(move)
        lock = self.locks[profile]
        if not lock.acquire(timeout=.1):
            raise HTTPException(429, "Player busy", headers={"Retry-After": "1"})
        try:
            bot = self.bots[profile]
            try:
                move, info = bot.choose(history, **options)
            except chess.engine.EngineTerminatedError:
                bot.start_sf(1)
                move, info = bot.choose(history, **options)
            if not board.is_legal(move):
                raise HTTPException(503, "Invalid player response")
            return move, info
        finally:
            lock.release()

    def reply(self, req: Request, board: chess.Board, response: Response,
              revision: str, control: str) -> dict:
        """The installed userscript strictly checks the legacy src/model pair."""
        start = time.monotonic()
        base = req.initial_clock_ms / 1000 if req.initial_clock_ms else (60 if control == "bullet" else 600)
        clock = base if req.clock_ms is None else req.clock_ms / 1000
        estimate_pressure = (req.clock_ms is None and control == "bullet"
                             and PLAYERS[req.personality] == "caruana")
        move, info = self.pick(req.personality, board, practice=True, clock=clock,
                               base=base, estimate_pressure=estimate_pressure)
        elapsed = round((time.monotonic() - start) * 1000)
        instant = control == "bullet" or (req.instant_book and info["known"])
        name = PLAYERS[req.personality]
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": "player-onnx-v1",
                                 "X-Compute-Ms": str(elapsed)})
        return dict(uci=move.uci(), candidates=[move.uci()], personality=req.personality,
                    player=name, backend_model=f"{name}/net.onnx", backend_selector="player-onnx-v1",
                    src="chessds", model="dsc-23m", selector="profiles-v2", style_version=req.style_version,
                    time_control=control, revision=revision, history_plies=len(board.move_stack),
                    response_ms=elapsed, think_ms=elapsed, think_time_ms=0 if instant else round(info["think"]*1000),
                    resign=info.get("resign", False), book_count=info["known"],
                    uses_stockfish=info["wp"] is not None, search_calls=int(info["wp"] is not None))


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
            result["think"] = info["think"]
            result["pace"] = info["pace"]
            if info.get("resign"):
                result["resign"] = True
            else:
                san.append(board.san(move))
                board.push(move)
                wp = info["wp"]
                result.update(move=move.uci(), offer=wp is not None and abs(wp-.5)<.02
                              and len(board.piece_map()) <= 12 and board.is_repetition(2))
        outcome = board.outcome(claim_draw=True)
        return dict(**result, fen=board.fen(), turn="w" if board.turn else "b",
                    legal=[m.uci() for m in board.legal_moves], san=san, check=board.is_check(),
                    over=outcome and dict(result=outcome.result(), why=outcome.termination.name.lower().replace("_"," ")))
