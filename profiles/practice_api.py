"""Local Maia practice API, separate from the legacy engine service."""
import logging
import os
import random
import secrets
import threading
from typing import Annotated, Literal

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .history import replay_position
from .practice import SELECTOR, PracticeProfiles, result_dict


class PracticeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    moves: list[Annotated[str, Field(min_length=4, max_length=5)]] = Field(
        default_factory=list, max_length=512
    )
    seed: int | None = None
    mode: Literal["signature", "raw", "coached"] = "signature"


def create_app(policy=None):
    app = FastAPI(title="Local Maia practice")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    runner = PracticeProfiles(policy=policy)
    lock = threading.Lock()

    @app.get("/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {
            "ok": True,
            "selector": SELECTOR,
            "uses_stockfish": False,
            "verified_profiles": sorted(getattr(runner.policy, "verified", ())),
            "resident_profiles": sorted(getattr(runner.policy, "engines", ())),
        }

    @app.post("/practice/move")
    def move(req: PracticeRequest, response: Response, x_move_key: str | None = Header(None)):
        key = os.getenv("MOVE_KEY")
        if key and not secrets.compare_digest(key.encode(), (x_move_key or "").encode()):
            raise HTTPException(401, "Invalid X-Move-Key")
        try:
            # FEN is the initial position if moves are included.
            board = replay_position(req.fen, req.moves)
            if board.is_game_over():
                raise ValueError("Finished position")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not lock.acquire(timeout=.65):
            raise HTTPException(429, "Maia busy", headers={"Retry-After": "1"})
        try:
            with runner:
                rng = None if req.seed is None else random.Random(req.seed)
                result = runner.pick(board, req.personality, rng=rng, mode=req.mode)
                data = result_dict(result, req.personality)
                data["model"] = runner.policy.filename(req.personality)
        except (RuntimeError, ValueError, TimeoutError, OSError, ImportError) as exc:
            logging.getLogger(__name__).exception("Maia practice selection failed")
            raise HTTPException(503, "Local Maia selection unavailable") from exc
        finally:
            lock.release()
        response.headers["Cache-Control"] = "no-store"
        return data

    return app


app = create_app()
