"""Authenticated Fly API for the Maia-only computer-practice profiles."""
import logging
import os
import random
import secrets
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import chess
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

from .history import HISTORY_PLIES, history_for_board, replay_position
from .practice import PracticeProfiles

TARGETS = {"tal": 2720, "hiraku": 3200}
REVISION = os.getenv("APP_REVISION", "local")
NATIVE = "maia-native-v1"
LOG = logging.getLogger("uvicorn.error")


class HistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root_fen: str = Field(max_length=128)
    moves: list[Annotated[str, Field(pattern=r"^[a-h][1-8][a-h][1-8][qrbn]?$")]] = Field(
        max_length=HISTORY_PLIES
    )


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    target_elo: Literal[2720, 3200, 1800, 1600]
    pipeline_version: Literal["multipv_reweight", "maia_sample_vet"] = "multipv_reweight"
    style_version: Literal["tuned-v1"] = "tuned-v1"
    mode: Literal["raw", "signature"] = "raw"
    seed: int | None = None
    clock_ms: int | None = Field(default=None, ge=0)
    side: Literal["w", "b"] | None = None
    account_rating: int | None = Field(default=None, ge=0)
    session_id: UUID | None = None
    session_game_number: int | None = None
    history: HistoryRequest | None = None


def move_key(supplied):
    configured = os.getenv("MOVE_KEY", "")
    if not configured:
        raise HTTPException(503, "Move access is not configured")
    if not secrets.compare_digest(configured.encode(), (supplied or "").encode()):
        raise HTTPException(401, "Invalid X-Move-Key")


def position(req):
    if req.target_elo != TARGETS[req.personality]:
        raise HTTPException(422, "Profile and rating preset mismatch")
    try:
        board = chess.Board(req.fen)
    except ValueError as exc:
        raise HTTPException(422, "Malformed FEN") from exc
    if not board.is_valid() or board.is_game_over():
        raise HTTPException(422, "Invalid or finished position")
    if req.history is not None:
        # A supplied history must identify both endpoints, including rights and counters.
        if len(req.fen.split()) != 6 or len(req.history.root_fen.split()) != 6:
            raise HTTPException(422, "History requires complete FENs")
        try:
            replayed = replay_position(req.history.root_fen, req.history.moves)
        except ValueError as exc:
            raise HTTPException(422, "Invalid position history") from exc
        if replayed.fen() != board.fen():
            raise HTTPException(422, "History does not reach the requested FEN")
        if replayed.is_game_over():
            raise HTTPException(422, "Invalid or finished position")
        board = replayed
    return board


def resident_safe():
    """Only materialize both profiles if the process has clear memory headroom."""
    mode = os.getenv("MAIA_RESIDENT_FP32", "auto")
    if mode != "auto":
        return mode == "1"
    for filename in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            n = int(Path(filename).read_text().strip())
        except (ValueError, OSError):
            continue
        return 1792 * 1024**2 <= n < 128 * 1024**3
    return False


def create_app(runner=None):
    lock = threading.Lock()
    ready = False
    startup_ms = None
    instance = runner

    @asynccontextmanager
    async def lifespan(app):
        nonlocal instance, ready, startup_ms
        if not os.getenv("MOVE_KEY"):
            raise RuntimeError("MOVE_KEY must be configured")
        if instance is None:
            import torch
            from .policy import Policy
            threads = int(os.getenv("MAIA_NATIVE_THREADS", "1"))
            if not 1 <= threads <= 4:
                raise RuntimeError("MAIA_NATIVE_THREADS must be between 1 and 4")
            torch.set_num_threads(threads)
            instance = PracticeProfiles(policy=Policy(resident_fp32=resident_safe()))
        t = time.monotonic()
        with instance:
            # Load both actual models before exposing a ready listener. A
            # transient Fly cold start is not a request-time model load.
            board = chess.Board()
            for profile in TARGETS:
                instance.pick(board, profile, mode="raw")
            startup_ms = round((time.monotonic()-t)*1000)
            ready = True
            try:
                yield
            finally:
                ready = False

    service = FastAPI(title="Maia computer-practice API", lifespan=lifespan)
    service.add_middleware(CORSMiddleware,
        allow_origins=["https://www.chess.com", "https://chess.com"],
        allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["content-type", "x-move-key"],
        expose_headers=["X-Pipeline", "X-Compute-Ms", "Retry-After"])

    def infer(action):
        if not ready:
            raise HTTPException(503, "Maia is warming up")
        if not lock.acquire(blocking=False):
            raise HTTPException(429, "Maia busy", headers={"Retry-After": "1"})
        try:
            return action(instance)
        except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
            LOG.exception("Maia inference failed")
            raise HTTPException(503, "Maia inference unavailable") from exc
        finally:
            lock.release()

    @service.get("/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        policy = getattr(instance, "policy", None)
        return dict(ok=ready, loaded=ready, revision=REVISION, selector=NATIVE,
                    uses_stockfish=False, search_calls=0, startup_ms=startup_ms,
                    history_max_plies=HISTORY_PLIES,
                    posture="rated-target", verified_profiles=sorted(getattr(policy, "verified", ())),
                    resident_profiles=sorted(getattr(policy, "engines", ())),
                    resident_fp32=getattr(policy, "resident_fp32", False))

    @service.post("/precompute")
    def precompute(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        history = history_for_board(board) if board.move_stack else None
        infer(lambda active: active.policy.logits(req.personality, board.fen(),
                                                   history=history, use_opening_cache=False))
        response.headers["Cache-Control"] = "no-store"
        return dict(cached=True, selector=NATIVE, search_calls=0, history_plies=len(board.move_stack))

    @service.post("/move")
    def move(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        seed = req.seed if req.seed is not None else secrets.randbits(64)
        start = time.monotonic()
        result = infer(lambda active: active.pick(board, req.personality,
                                                     rng=random.Random(seed), mode=req.mode))
        if not board.is_legal(result.choice.move):
            raise HTTPException(503, "Maia returned an invalid move")
        elapsed = round((time.monotonic()-start)*1000)
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": NATIVE,
                                 "X-Compute-Ms": str(elapsed)})
        return dict(
            uci=result.choice.move.uci(), personality=req.personality,
            model=instance.policy.filename(req.personality), src="maia",
            # Older arrow helpers require this API label. backend_selector
            # is the actual algorithm; the requested legacy pipeline names
            # are accepted only as compatibility parameters.
            selector="profiles-v2", backend_selector=NATIVE, style_version=req.style_version,
            uses_stockfish=False, search_calls=0, cp=None, delta_cp=None,
            timing=dict(maia_ms=round(result.maia_ms), search_ms=0, queue_ms=0,
                        selection_ms=round(result.guard_ms)),
            think_ms=elapsed, revision=REVISION, mode=req.mode,
            history_plies=result.history_plies,
            requested_target=req.target_elo, game_mode="normal", opening_id="",
            clock_multiplier=1, form_multiplier=1,
        )

    @service.get("/admin/form_multiplier")
    def form_multiplier(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"form_multiplier": 1.0}

    return service


app = create_app()
