"""Authenticated, single-checkpoint ChessDS API for computer practice."""
import logging
import os
import random
import secrets
import threading
import time
from contextlib import asynccontextmanager
from math import exp

import chess
from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from .dsc_policy import DSCPolicy
from .dsc_personality import adapt_opening
from .history import HISTORY_PLIES
from .practice_http import TARGETS, Request, move_key, position

REVISION = os.getenv("APP_REVISION", "local")
SELECTOR = "chessds-dsc-v1"
LOG = logging.getLogger("uvicorn.error")


def context(req):
    return req.time_control or ("bullet" if req.mode == "raw" else "rapid")


def choose(board, profile, log_priors, *, rng, mode):
    log_priors, evidence = adapt_opening(board, profile, log_priors)
    roots = sorted(log_priors, key=lambda uci: (-log_priors[uci], uci))[:6]
    best = log_priors[roots[0]]
    pool = [uci for uci in roots if log_priors[uci] - best >= -2.302585093]
    # Keep one neural evaluation in both modes. Time-control conditioning
    # changes by mode, but don't retune sampling without an evaluation.
    temperature = .85
    uci = rng.choices(pool, [exp((log_priors[m] - best) / temperature) for m in pool], k=1)[0]
    return chess.Move.from_uci(uci), evidence, pool


def create_app(policy=None):
    lock = threading.Lock()
    ready = False
    startup_ms = None
    verified = set()

    @asynccontextmanager
    async def lifespan(app):
        nonlocal policy, ready, startup_ms
        if not os.getenv("MOVE_KEY"):
            raise RuntimeError("MOVE_KEY must be configured")
        started = time.monotonic()
        if policy is None:
            import torch
            threads = int(os.getenv("DSC_NATIVE_THREADS", "1"))
            if not 1 <= threads <= 4:
                raise RuntimeError("DSC_NATIVE_THREADS must be between 1 and 4")
            torch.set_num_threads(threads)
            policy = DSCPolicy()
        board = chess.Board()
        p = policy.predict(board, time_control="bullet")
        for profile in TARGETS:
            move, _, _ = choose(board, profile, p.log_priors, rng=random.Random(1), mode="raw")
            if not board.is_legal(move) or p.model_id != "dsc-23m":
                raise RuntimeError("DSC profile smoke failed")
            verified.add(profile)
        startup_ms = round((time.monotonic() - started) * 1000)
        ready = True
        try:
            yield
        finally:
            ready = False
            verified.clear()

    service = FastAPI(title="ChessDS computer-practice API", lifespan=lifespan)
    service.add_middleware(
        CORSMiddleware, allow_origins=["https://www.chess.com", "https://chess.com"],
        allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["content-type", "x-move-key"],
        expose_headers=["X-Pipeline", "X-Compute-Ms", "Retry-After"],
    )

    def infer(board, control):
        if not ready:
            raise HTTPException(503, "ChessDS is warming up")
        queued_at = time.monotonic()
        if not lock.acquire(timeout=.10):
            raise HTTPException(429, "ChessDS busy", headers={"Retry-After": "1"})
        try:
            started = time.monotonic()
            prediction = policy.predict(board, time_control=control)
            return prediction, round((started - queued_at) * 1000), round((time.monotonic() - started) * 1000)
        except (RuntimeError, ValueError, OSError, TimeoutError) as exc:
            LOG.exception("ChessDS inference failed")
            raise HTTPException(503, "ChessDS inference unavailable") from exc
        finally:
            lock.release()

    @service.get("/", include_in_schema=False)
    def source():
        ref = REVISION if len(REVISION) == 40 else "two-profile-calibration"
        return {
            "service": "ChessDS computer practice",
            "source": f"https://github.com/p4stuckonrepeat/maia-bot/tree/{ref}",
            "notices": f"https://github.com/p4stuckonrepeat/maia-bot/blob/{ref}/DSC-NOTICES.md",
            "model_author": "Albert W. Hamood (ChessDS)",
        }

    @service.get("/health")
    def health(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return dict(ok=ready, loaded=ready, revision=REVISION, selector=SELECTOR,
                    model="dsc-23m", uses_stockfish=False, search_calls=0,
                    history_max_plies=HISTORY_PLIES, startup_ms=startup_ms,
                    verified_profiles=sorted(verified),
                    profile_basis="shared-dsc-plus-recorded-openings")

    @service.post("/precompute")
    def precompute(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        response.headers["Cache-Control"] = "no-store"
        # Models are resident before readiness; avoid spinning CPU for a legacy
        # compatibility endpoint that otherwise wouldn't use the result.
        if not ready:
            raise HTTPException(503, "ChessDS is warming up")
        return dict(cached=False, selector=SELECTOR, search_calls=0, history_plies=len(board.move_stack))

    @service.post("/move")
    def move(req: Request, response: Response, x_move_key: str | None = Header(None)):
        move_key(x_move_key)
        board = position(req)
        seed = req.seed if req.seed is not None else secrets.randbits(64)
        start = time.monotonic()
        prediction, queue_ms, dsc_ms = infer(board, context(req))
        inferred = time.monotonic()
        selected, evidence, candidates = choose(board, req.personality, prediction.log_priors,
                                                rng=random.Random(seed), mode=req.mode)
        if not board.is_legal(selected) or prediction.model_id != "dsc-23m":
            raise HTTPException(503, "ChessDS returned an invalid move")
        ended = time.monotonic()
        elapsed = round((ended - start) * 1000)
        response.headers.update({"Cache-Control": "no-store", "X-Pipeline": SELECTOR,
                                 "X-Compute-Ms": str(elapsed)})
        return dict(
            uci=selected.uci(), personality=req.personality, model=prediction.model_id,
            src="chessds", selector="profiles-v2", backend_selector=SELECTOR,
            style_version=req.style_version, mode=req.mode, time_control=prediction.time_control,
            uses_stockfish=False, search_calls=0, cp=None, delta_cp=None,
            timing=dict(dsc_ms=dsc_ms, search_ms=0, queue_ms=queue_ms,
                        selection_ms=round((ended - inferred) * 1000)),
            think_ms=elapsed, revision=REVISION, history_plies=prediction.history_plies,
            profile_source=evidence.source,
            candidates=candidates,
            requested_target=req.target_elo, game_mode="normal", opening_id="",
            clock_multiplier=1, form_multiplier=1,
        )

    @service.get("/admin/form_multiplier")
    def form_multiplier(response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"form_multiplier": 1.0}

    return service


app = create_app()
