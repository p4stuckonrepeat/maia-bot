import logging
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

from profiles.policy import Policy
from profiles.style import distribution

TARGETS = {"tal": {2720: 2700, 1800: 1800}, "hiraku": {3200: 3190, 1600: 1600}}
WINDOW = {"tal": (800, 4000), "hiraku": (150, 800)}
MODE = os.getenv("POSTURE", "demo")
if MODE not in ("demo", "rated-reduced", "rated-target"):
    raise ValueError("Invalid POSTURE")
policy = Policy()
lock = threading.Lock()
engine = None
last = {}
stats = {"overruns": 0, "moves": 0}


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    target_elo: Literal[2720, 3200, 1800, 1600]
    style_version: Literal["tuned-v1", "astral-v1"] = "tuned-v1"


def validate(req, token):
    key = os.getenv("MOVE_KEY")
    if key and not secrets.compare_digest(key.encode(), (token or "").encode()):
        raise HTTPException(401, "Invalid X-Move-Key")
    if req.target_elo not in TARGETS[req.personality]:
        raise HTTPException(422, "Profile and rating mismatch")
    if MODE != "demo" and (req.style_version != "tuned-v1" or
                           (MODE == "rated-reduced") != (req.target_elo < 2000)):
        raise HTTPException(403, "Preset disabled by POSTURE")
    try:
        board = chess.Board(req.fen)
    except ValueError:
        raise HTTPException(422, "Malformed FEN")
    if not board.is_valid() or board.is_game_over():
        raise HTTPException(422, "Invalid or finished position")
    return board


def search(board, elo, ms):
    global engine
    if engine is None:
        engine = chess.engine.SimpleEngine.popen_uci(os.getenv("STOCKFISH", "/usr/games/stockfish"))
        engine.configure({"Threads": 1, "Hash": 16, "UCI_LimitStrength": True})
    try:
        data = engine.analyse(board, chess.engine.Limit(time=ms/1000),
                              multipv=5, options={"UCI_Elo": elo})
    except (chess.engine.EngineError, TimeoutError, OSError):
        engine.close()
        engine = None
        raise
    lines = [(i["pv"], i["score"].pov(board.turn).score(mate_score=100000))
             for i in data if i.get("pv") and "score" in i]
    if len({pv[0] for pv, _ in lines}) != min(5, board.legal_moves.count()):
        raise HTTPException(503, "Incomplete MultiPV")
    return lines


@asynccontextmanager
async def lifespan(app):
    global engine
    yield
    if engine:
        engine.close()
        engine = None


app = FastAPI(lifespan=lifespan)


@app.get("/health")
def health():
    return dict(ok=True, posture=MODE, loaded=policy.active, calibrated=False,
                cache=policy.logits.cache_info()._asdict(), **stats)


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
    lo, hi = WINDOW[p]
    enter()
    try:
        target = random.randint(lo, hi)
        while last.get(p) == target:
            target = random.randint(lo, hi)
        last[p] = target
        logits = policy.logits(p, board.fen())
        ms = 350 if p == "tal" else 100
        lines = search(board, TARGETS[p][req.target_elo], ms)
        dist = distribution(board, lines, logits, p, req.style_version)
        uci = random.choices(list(dist), weights=list(dist.values()))[0]
        if os.getenv("PONDER", "1") == "1":
            pv = next(line for line, _ in lines if line[0].uci() == uci)
            tasks.add_task(predict, p, board, pv)
    finally:
        lock.release()
    elapsed = lambda: (time.monotonic() - start) * 1000
    response.headers["X-Compute-Ms"] = str(round(elapsed()))
    time.sleep(max(0, (target - elapsed()) / 1000))
    actual = round(elapsed())
    stats["moves"] += 1
    stats["overruns"] += int(actual > hi)
    return dict(uci=uci, style_version=req.style_version, src="maia", think_ms=actual)
