import logging
from uuid import UUID
from fastapi.middleware.cors import CORSMiddleware
import os
import random
import secrets
import threading
import time
from contextlib import asynccontextmanager
from typing import Literal

import chess
import chess.engine
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from profiles.offline import OfflineProfiles, result_dict
from profiles.policy import Policy
from profiles.style import distribution, style_weights
from profiles.vet import K_CP, vet, base_k
from profiles.difficulty import clock_factor, daily_form, game_for

TARGETS = {"tal": {2720: 2700, 1800: 1800}, "hiraku": {3200: 3190, 1600: 1600}}
MODE = os.getenv("POSTURE", "demo")
if MODE not in ("demo", "rated-reduced", "rated-target"):
    raise ValueError("Invalid POSTURE")
policy = Policy()
lock = threading.Lock()
engine = None
practice = None
stats = {"overruns": 0, "moves": 0}


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: UUID | None = None
    session_game_number: int | None = None
    clock_ms: int | None = Field(default=None, ge=0)
    side: Literal["w", "b"] | None = None
    account_rating: int | None = Field(default=None, ge=0)
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    target_elo: Literal[2720, 3200, 1800, 1600]
    pipeline_version: Literal["multipv_reweight", "maia_sample_vet"] = "multipv_reweight"
    style_version: Literal["tuned-v1", "astral-v1"] = "tuned-v1"


class PracticeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    seed: int | None = None


def require_key(token):
    key = os.getenv("MOVE_KEY")
    if key and not secrets.compare_digest(key.encode(), (token or "").encode()):
        raise HTTPException(401, "Invalid X-Move-Key")


def parse_position(fen):
    try:
        board = chess.Board(fen)
    except ValueError:
        raise HTTPException(422, "Malformed FEN")
    if not board.is_valid() or board.is_game_over():
        raise HTTPException(422, "Invalid or finished position")
    return board


def validate(req, token):
    require_key(token)
    if req.target_elo not in TARGETS[req.personality]:
        raise HTTPException(422, "Profile and rating mismatch")
    if MODE != "demo" and (req.style_version != "tuned-v1" or
                           (MODE == "rated-reduced") != (req.target_elo < 2000)):
        raise HTTPException(403, "Preset disabled by POSTURE")
    return parse_position(req.fen)


def search(board, elo, ms, full=False):
    global engine
    width = board.legal_moves.count() if full else 5
    options = ({"UCI_LimitStrength": False, "Skill Level": 20} if full or elo >= 2700 else
               {"UCI_LimitStrength": True, "UCI_Elo": elo})
    if engine is None:
        engine = chess.engine.SimpleEngine.popen_uci(os.getenv("STOCKFISH", "/usr/games/stockfish"))
        engine.configure({"Threads": 1, "Hash": 16, "UCI_LimitStrength": True})
    if "UCI_Elo" in options:
        options["UCI_Elo"] = max(engine.options["UCI_Elo"].min, elo)
    try:
        data = engine.analyse(board, chess.engine.Limit(time=ms/1000),
                              multipv=width, options=options)
    except (chess.engine.EngineError, TimeoutError, OSError):
        engine.close()
        engine = None
        raise
    lines = [(i["pv"], i["score"].pov(board.turn).score(mate_score=100000))
             for i in data if i.get("pv") and "score" in i]
    if len({pv[0] for pv, _ in lines}) != min(width, board.legal_moves.count()):
        raise HTTPException(503, "Incomplete MultiPV")
    return lines


def candidates(lines, target, k=None):
    best = max(cp for _, cp in lines)
    # Keep the strongest mating line. Otherwise allow close alternatives only.
    limit = 0 if abs(best) > 90000 else (min(30, base_k(target)) if k is None else k)
    return [(pv, cp) for pv, cp in lines if best - cp <= limit]


def select(board, req, rng=random, timing=None, *, target=None, k=None):
    p = req.personality
    start = time.monotonic()
    hits = policy.logits.cache_info().hits
    was_loaded = p in policy.engines
    logits = policy.logits(p, board.fen())
    searched = time.monotonic()
    full = req.pipeline_version == "maia_sample_vet"
    # The vet pipeline needs a PV for each possible sacrifice. Evaluate
    # every legal root once so that the global best is never sample-dependent.
    target = req.target_elo if target is None else target
    ms = 350 if p == "tal" and (full or target < 2000) else 100
    lines = search(board, TARGETS[p].get(target, target), ms, full)
    if timing is not None:
        timing.update(resident=was_loaded, maia_ms=round((searched-start)*1000),
                      search_ms=round((time.monotonic()-searched)*1000),
                      opening_hit=policy.opening(p, board.fen()) is not None,
                      cache_hit=policy.logits.cache_info().hits > hits or policy.opening(p, board.fen()) is not None)
    if not full and (target >= 2000 or k is not None):
        lines = candidates(lines, target, k)
    if not full and target >= 2000:
        dist = style_weights(board, lines, logits, p)
    else:
        dist = distribution(board, lines, logits, p, req.style_version)
    scores = {pv[0].uci(): cp for pv, cp in lines}
    if full:
        uci, count = vet(dist, scores, target, rng, k=k)
    elif target >= 2000:
        uci, count = max(dist, key=dist.get), None
    else:
        uci, count = rng.choices(list(dist), weights=list(dist.values()))[0], None
    pv = next(line for line, _ in lines if line[0].uci() == uci)
    return uci, pv, count, max(scores.values()) - scores[uci]


@asynccontextmanager
async def lifespan(app):
    global engine, practice
    # Warm both resident checkpoints and Stockfish before dispatching requests.
    if MODE == "rated-target" and os.getenv("WARM_PROFILES", "1") == "1":
        start = time.monotonic()
        board = chess.Board()
        for profile in ("hiraku", "tal"):
            # Exercise each resident model even when the start position is precomputed.
            probe = chess.Board("7k/8/8/8/4P3/8/8/K7 w - - 0 1")
            policy.logits(profile, probe.fen())
        search(board, 2700, 100)
        stats["startup_ms"] = round((time.monotonic() - start) * 1000)
    try:
        yield
    finally:
        if practice is not None:
            runner, practice = practice, None
            await run_in_threadpool(runner.__exit__, None, None, None)
        if engine:
            engine.close()
            engine = None


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
REVISION = os.getenv("APP_REVISION", "local")


@app.get("/health")
def health():
    return dict(ok=True, revision=REVISION, verified_profiles=sorted(policy.verified), posture=MODE, loaded=policy.active, resident_profiles=sorted(policy.engines), calibrated=False,
                cache=policy.logits.cache_info()._asdict(), **stats)


@app.get("/admin/form_multiplier")
def form_multiplier(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"form_multiplier": daily_form()}


def enter():
    if not lock.acquire(timeout=.65):
        raise HTTPException(429, "Engine busy")


@app.post("/precompute")
def precompute(req: Request, x_move_key: str | None = Header(None)):
    board = validate(req, x_move_key)
    enter()
    try:
        policy.logits(req.personality, board.fen())
        return {"cached": True}
    finally:
        lock.release()


def predict(profile, board, pv):
    # The next FEN is unknown. Speculate only one reply and never queue work.
    if len(pv) < 2 or not lock.acquire(blocking=False):
        return
    try:
        for move in pv[:2]:
            board.push(move)
        if not board.is_game_over():
            policy.logits(profile, board.fen())
    except Exception:
        logging.exception("Speculative warm failed")
    finally:
        lock.release()


@app.post("/move")
def move(req: Request, response: Response, tasks: BackgroundTasks, x_move_key: str | None = Header(None)):
    start = time.monotonic()
    board = validate(req, x_move_key)
    p = req.personality
    enter()
    try:
        timing = dict(queue_ms=round((time.monotonic()-start)*1000))
        game = None
        if req.session_id is not None and req.session_game_number is not None:
            game = game_for(req.session_id, req.session_game_number)
        mode = game.mode if game else "normal"
        clock = clock_factor(req.clock_ms)
        form = daily_form() if game else 1.0
        target = req.target_elo
        if req.account_rating is not None:
            target = min(target, req.account_rating + 150)
        k = (250 if mode == "reduced" else base_k(target)) * clock * form
        book = game.opening(p, board) if game else None
        if book:
            uci, pv, count, loss = book, [], None, None
            timing.update(opening_hit=True, cache_hit=False, maia_ms=0, search_ms=0,
                          resident=p in policy.engines)
        else:
            override = game is not None or clock != 1 or target != req.target_elo
            uci, pv, count, loss = select(board, req, timing=timing, target=target,
                                          k=k if override else None)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Pipeline"] = req.pipeline_version
        if count is not None:
            response.headers["X-K-Cp"] = f"{k:g}"
            response.headers["X-Survivors"] = str(count)
            response.headers["X-Delta-Cp"] = str(loss)
        if MODE != "rated-target" and os.getenv("PONDER", "0") == "1":
            tasks.add_task(predict, p, board, pv)
    finally:
        lock.release()
    # No artificial sleep — return as soon as Maia + Stockfish finish.
    actual = round((time.monotonic() - start) * 1000)
    response.headers["X-Compute-Ms"] = str(actual)
    stats["moves"] += 1
    logging.getLogger("uvicorn.error").info("profile=%s revision=%s ms=%s timing=%s", p, REVISION, actual, timing)
    return dict(uci=uci, personality=p, game_mode=mode, clock_multiplier=clock,
                form_multiplier=form, effective_target=target, opening_id=game.seed if game else "",
                selector="book" if book else "profiles-v2" if req.pipeline_version == "multipv_reweight" and target >= 2000 else "legacy", model=policy.filename(p), revision=REVISION,
                timing=timing, delta_cp=loss, style_version=req.style_version, src="book" if book else "maia", think_ms=actual)


@app.post("/practice/move")
def practice_move(req: PracticeRequest, response: Response, x_move_key: str | None = Header(None)):
    """Opt-in local demo. The legacy /move contract and default are unchanged."""
    global practice
    if MODE != "demo" or os.getenv("ENABLE_LOCAL_PRACTICE") != "1":
        raise HTTPException(404, "Local practice is disabled")
    require_key(x_move_key)
    board = parse_position(req.fen)
    enter()
    try:
        if practice is None:
            practice = OfflineProfiles(policy=policy).__enter__()
        rng = None if req.seed is None else random.Random(req.seed)
        result = practice.pick(board, req.personality, rng=rng)
    except (RuntimeError, ValueError, TimeoutError, OSError):
        logging.getLogger("uvicorn.error").exception("Local practice selector failed")
        if practice is not None:
            runner, practice = practice, None
            runner.__exit__(None, None, None)
        raise HTTPException(503, "Local practice selector unavailable")
    finally:
        lock.release()
    response.headers["Cache-Control"] = "no-store"
    return dict(result_dict(result, req.personality), selector="profile-first-v1",
                model=policy.filename(req.personality))
