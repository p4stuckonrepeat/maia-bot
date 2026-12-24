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

    def pick(self, profile: str, board: chess.Board) -> tuple[chess.Move, dict]:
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
                move, info = bot.choose(history)
            except chess.engine.EngineTerminatedError:
                bot.start_sf(1)
                move, info = bot.choose(history)
            if not board.is_legal(move):
                raise HTTPException(503, "Invalid player response")
            return move, info
        finally:
            lock.release()

    def reply(self, req: Request, board: chess.Board, response: Response,
              revision: str, control: str) -> dict:
        """The installed userscript strictly checks the legacy src/model pair."""
        start = time.monotonic()
        move, info = self.pick(req.personality, board)
        elapsed = round((time.monotonic() - start) * 1000)
        name = PLAYERS[req.personality]
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": "player-onnx-v1",
                                 "X-Compute-Ms": str(elapsed)})
        return dict(uci=move.uci(), candidates=[move.uci()], personality=req.personality,
                    player=name, backend_model=f"{name}/net.onnx", backend_selector="player-onnx-v1",
                    src="chessds", model="dsc-23m", selector="profiles-v2", style_version=req.style_version,
                    time_control=control, revision=revision, history_plies=len(board.move_stack),
                    response_ms=elapsed, think_ms=elapsed, think_time_ms=0, book_count=info["known"],
                    uses_stockfish=info["wp"] is not None, search_calls=int(info["wp"] is not None))
