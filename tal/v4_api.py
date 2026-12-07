"""Tal v4 live API — stateful session-based architecture.

Authenticated requests, persistent game history, server-side validation,
controlled model inference, and retrospective analysis.

The underlying model and checkpoint remain unchanged from the Tal v2 line.
Includes v2-compatible /practice/* and GET /analyze aliases.
"""
from __future__ import annotations

import io
import json
import os
import random
import secrets
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Literal

import chess
import chess.pgn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from bot.engine import Maia
from bot.book import key

checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "candidate.pt"))
if not checkpoint.is_file():
    raise RuntimeError("Tal checkpoint missing (set TAL_CHECKPOINT)")
model = Maia("maia3-79m", str(checkpoint))
book = json.loads(Path("book-tal.json").read_text())
DEFAULT_CFG = {"elo": 2600, "oppo_elo": 2600, "temperature": 0.6, "top_p": 1.0}

_warmup = os.environ.get("TAL_WARMUP", "0") == "1"
if _warmup:
    try:
        model.choose(chess.Board(), DEFAULT_CFG, candidates=2)
    except Exception as _exc:  # noqa: BLE001
        print(f"warmup warning: {_exc}", flush=True)

API_KEY = os.environ.get("TAL_API_KEY") or os.environ.get("API_KEY") or ""

def require_auth(x_api_key: str | None = Header(default=None, alias="X-API-Key"),
                 authorization: str | None = Header(default=None)):
    if not API_KEY:
        return
    token = None
    if x_api_key:
        token = x_api_key.strip()
    elif authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or not secrets.compare_digest(token, API_KEY):
        raise HTTPException(401, "Invalid or missing API key")

INFERENCE_SEM = threading.Semaphore(int(os.environ.get("TAL_MAX_CONCURRENT", "2")))
RATE_WINDOW = 60.0
RATE_LIMIT = int(os.environ.get("TAL_RATE_LIMIT", "30"))
rate_buckets: dict[str, list[float]] = defaultdict(list)
rate_lock = threading.Lock()

def check_rate(session_id: str):
    now = time.monotonic()
    with rate_lock:
        times = rate_buckets[session_id]
        rate_buckets[session_id] = [t for t in times if now - t < RATE_WINDOW]
        if len(rate_buckets[session_id]) >= RATE_LIMIT:
            raise HTTPException(429, "Rate limit exceeded for this session")
        rate_buckets[session_id].append(now)

def choose_move(board: chess.Board, cfg: dict, candidates: int = 4):
    if not INFERENCE_SEM.acquire(timeout=180):
        raise HTTPException(503, "Inference capacity reached")
    try:
        sampled, top, _ = model.choose(board, cfg, candidates=candidates)
        return sampled, top
    finally:
        INFERENCE_SEM.release()

SESSION_TTL = int(os.environ.get("TAL_SESSION_TTL", "7200"))
SESSION_MAX = int(os.environ.get("TAL_SESSION_MAX", "256"))
STRENGTH_ELO = {"club": 1800, "advanced": 2200, "master": 2600}

sessions: dict[str, dict] = {}
sessions_lock = threading.Lock()

def _purge_expired():
    now = time.monotonic()
    dead = [sid for sid, s in sessions.items() if now - s["updated"] > SESSION_TTL]
    for sid in dead:
        sessions.pop(sid, None)
        rate_buckets.pop(sid, None)

def get_session(session_id: str) -> dict:
    with sessions_lock:
        _purge_expired()
        s = sessions.get(session_id)
        if s is None:
            raise HTTPException(404, "Session not found or expired")
        s["updated"] = time.monotonic()
        return s

app = FastAPI(
    title="Tal v4 live API",
    version="4.0.4",
    description=(
        "Stateful session-based Tal API with v2 practice aliases. "
        "Model/checkpoint unchanged."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
)

class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["white", "black"] = "white"
    strength: Literal["club", "advanced", "master"] = "advanced"
    fen: str | None = Field(default=None, max_length=150)

class MoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    move: str = Field(min_length=4, max_length=5)

class PracticeMoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game_id: str = Field(min_length=16, max_length=64)
    move: str = Field(min_length=4, max_length=5)

class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str | None = Field(default=None, min_length=16, max_length=64)
    pgn: str | None = Field(default=None, max_length=40000)
    max_positions: int = Field(default=12, ge=1, le=32)

class StudyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(default=chess.STARTING_FEN, max_length=150)
    moves: list[str] = Field(default_factory=list, max_length=300)

def session_view(sid: str, s: dict, tal_move: dict | None = None) -> dict:
    board: chess.Board = s["board"]
    done = board.is_game_over(claim_draw=True) or len(board.move_stack) >= 300
    result = (
        board.result(claim_draw=True)
        if board.is_game_over(claim_draw=True)
        else ("1/2-1/2" if done else "*")
    )
    return {
        "session_id": sid,
        "game_id": sid,  # v2 practice clients expect game_id
        "fen": board.fen(),
        "moves": [m.uci() for m in board.move_stack],
        "history": s["history"],
        "human_side": "white" if s["human"] else "black",
        "strength": s["strength"],
        "conditioning_elo": STRENGTH_ELO[s["strength"]],
        "tal_move": tal_move,
        "done": done,
        "result": result,
        "api_version": "4.0.4",
    }

def _book_or_model_move(board: chess.Board, strength: str) -> tuple[chess.Move, str, float | None]:
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(legal[u], n) for u, n in entries.items() if u in legal and n > 0]
    if recorded and board.fullmove_number <= 12:
        move = random.choices([m for m, n in recorded], weights=[n for m, n in recorded])[0]
        return move, "BOOK", None
    elo = STRENGTH_ELO[strength]
    local_cfg = {"elo": elo, "oppo_elo": elo, "temperature": 0.8, "top_p": 0.95}
    sampled, top = choose_move(board, local_cfg, candidates=4)
    if sampled not in board.legal_moves:
        raise HTTPException(503, "Model returned an illegal move")
    policy = float(max(top, key=lambda x: x["policy"])["policy"]) if top else None
    return sampled, "TAL_MODEL", policy

def predict_one(board: chess.Board) -> dict:
    if board.is_game_over():
        return {"best": None, "uci": None, "source": "END"}
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(u, n) for u, n in entries.items() if u in legal]
    if recorded:
        u, n = max(recorded, key=lambda x: (x[1], x[0]))
        return {"best": board.san(legal[u]), "uci": u, "source": "BOOK", "count": n}
    _, top = choose_move(board, DEFAULT_CFG, candidates=4)
    if not top:
        raise HTTPException(503, "No model candidates")
    best = max(top, key=lambda x: x["policy"])
    return {
        "best": board.san(best["move"]),
        "uci": best["move"].uci(),
        "source": "TAL_MODEL",
        "policy": float(best["policy"]),
        "candidates": [
            {"uci": c["move"].uci(), "policy": float(c["policy"])} for c in top
        ],
    }

@app.get("/")
@app.get("/health")
def health():
    with sessions_lock:
        n = len(sessions)
    return {
        "ok": True,
        "api_version": "4.0.4",
        "architecture": "stateful-session",
        "model": "tal-v2-blocks-2 (unchanged checkpoint)",
        "auth": bool(API_KEY),
        "active_sessions": n,
        "session_ttl_s": SESSION_TTL,
        "max_concurrent_inference": int(os.environ.get("TAL_MAX_CONCURRENT", "2")),
        "endpoints": {
            "session": "POST /session, GET /session/{id}, POST /session/{id}/move",
            "practice": "POST /practice/new, POST /practice/move (v2 aliases)",
            "study": "POST /study",
            "analyze": "GET /analyze?fen=..., POST /analyze",
        },
    }

@app.get("/session")
def session_help():
    """Avoid bare 405 when clients GET /session by mistake."""
    return {
        "ok": True,
        "hint": "Use POST /session or POST /practice/new to start a game",
        "body": {"side": "white|black", "strength": "club|advanced|master"},
    }

@app.post("/session", dependencies=[Depends(require_auth)])
def create_session(req: SessionCreate):
    try:
        board = chess.Board(req.fen) if req.fen else chess.Board()
        if not board.is_valid():
            raise ValueError("Invalid FEN")
    except ValueError as e:
        raise HTTPException(400, str(e))

    with sessions_lock:
        _purge_expired()
        if len(sessions) >= SESSION_MAX:
            raise HTTPException(503, "Session capacity reached")
        sid = secrets.token_urlsafe(24)
        s = {
            "board": board,
            "human": req.side == "white",
            "strength": req.strength,
            "history": [],
            "updated": time.monotonic(),
            "created": time.monotonic(),
            "busy": False,
        }
        sessions[sid] = s

    tal_move = None
    if not s["human"]:
        try:
            with sessions_lock:
                if s.get("busy"):
                    raise HTTPException(409, "Session busy")
                s["busy"] = True
            try:
                if not board.is_game_over(claim_draw=True):
                    move, source, policy = _book_or_model_move(board, s["strength"])
                    san = board.san(move)
                    board.push(move)
                    tal_move = {"san": san, "uci": move.uci(), "source": source, "policy": policy, "by": "tal"}
                    s["history"].append(tal_move)
            finally:
                with sessions_lock:
                    s["busy"] = False
                    s["updated"] = time.monotonic()
        except Exception:
            with sessions_lock:
                sessions.pop(sid, None)
            raise
    return session_view(sid, s, tal_move)

@app.get("/session/{session_id}", dependencies=[Depends(require_auth)])
def get_session_state(session_id: str):
    s = get_session(session_id)
    return session_view(session_id, s)

@app.post("/session/{session_id}/move", dependencies=[Depends(require_auth)])
def play_move(session_id: str, req: MoveRequest):
    check_rate(session_id)

    with sessions_lock:
        _purge_expired()
        s = sessions.get(session_id)
        if s is None:
            raise HTTPException(404, "Session not found or expired")
        if s.get("busy"):
            raise HTTPException(409, "Session busy")
        board: chess.Board = s["board"]
        if board.is_game_over(claim_draw=True) or len(board.move_stack) >= 300:
            raise HTTPException(409, "Game already finished")
        if board.turn != s["human"]:
            raise HTTPException(409, "Not your turn")
        try:
            move = board.parse_uci(req.move)
        except ValueError:
            raise HTTPException(400, "Illegal or malformed move")
        if move not in board.legal_moves:
            raise HTTPException(400, "Illegal move")
        san = board.san(move)
        board.push(move)
        s["history"].append({"san": san, "uci": move.uci(), "source": "HUMAN", "by": "human"})
        s["busy"] = True
        s["updated"] = time.monotonic()
        strength = s["strength"]

    tal_move = None
    try:
        if not board.is_game_over(claim_draw=True) and len(board.move_stack) < 300:
            if board.turn != s["human"]:
                tmove, source, policy = _book_or_model_move(board, strength)
                tsan = board.san(tmove)
                board.push(tmove)
                tal_move = {"san": tsan, "uci": tmove.uci(), "source": source, "policy": policy, "by": "tal"}
                s["history"].append(tal_move)
    except Exception:
        with sessions_lock:
            board.pop()
            s["history"].pop()
            s["busy"] = False
            s["updated"] = time.monotonic()
        raise
    finally:
        with sessions_lock:
            s["busy"] = False
            s["updated"] = time.monotonic()

    return session_view(session_id, s, tal_move)

# ---------------------------------------------------------------------------
# v2 practice aliases (same session store)
# ---------------------------------------------------------------------------
@app.post("/practice/new", dependencies=[Depends(require_auth)])
def practice_new(req: SessionCreate):
    return create_session(req)

@app.post("/practice/move", dependencies=[Depends(require_auth)])
def practice_move(req: PracticeMoveBody):
    return play_move(req.game_id, MoveRequest(move=req.move))

@app.post("/study", dependencies=[Depends(require_auth)])
def study(req: StudyRequest):
    try:
        board = chess.Board(req.fen)
        if not board.is_valid():
            raise ValueError("Invalid position")
        for uci in req.moves:
            board.push_uci(uci)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return predict_one(board)

@app.get("/analyze", dependencies=[Depends(require_auth)])
def analyze_get(fen: str = chess.STARTING_FEN):
    """v2 legacy single-position analysis."""
    return study(StudyRequest(fen=fen))

@app.post("/analyze", dependencies=[Depends(require_auth)])
def analyze(req: AnalyzeRequest | StudyRequest):
    if isinstance(req, StudyRequest):
        return study(req)

    if req.session_id:
        s = get_session(req.session_id)
        board = chess.Board()
        moves = list(s["board"].move_stack)
        comparisons = []
        n = min(req.max_positions, len(moves))
        if n == 0:
            return {"session_id": req.session_id, "positions_reviewed": 0, "review": []}
        indices = {i * len(moves) // n for i in range(n)}
        for i, move in enumerate(moves):
            if i in indices:
                pred = predict_one(board)
                comparisons.append({
                    "ply": i + 1,
                    "played": board.san(move),
                    "played_uci": move.uci(),
                    "matches_tal": pred.get("uci") == move.uci(),
                    "tal_uci": pred.get("uci"),
                    "source": pred.get("source"),
                })
            board.push(move)
        matches = sum(1 for c in comparisons if c["matches_tal"])
        return {
            "session_id": req.session_id,
            "plies": len(moves),
            "positions_reviewed": len(comparisons),
            "matches": matches,
            "match_rate": matches / len(comparisons) if comparisons else 0.0,
            "review": comparisons,
        }

    if not req.pgn:
        raise HTTPException(400, "Provide session_id or pgn")

    stream = io.StringIO(req.pgn)
    try:
        game = chess.pgn.read_game(stream)
        if game is None or game.errors or chess.pgn.read_game(stream) is not None:
            raise ValueError("Provide exactly one valid PGN game")
        board = game.board()
        moves = list(game.mainline_moves())
        if not board.is_valid() or not 1 <= len(moves) <= 400:
            raise ValueError("Invalid or unsupported game")
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))

    n = min(req.max_positions, len(moves))
    indices = {i * len(moves) // n for i in range(n)}
    comparisons = []
    for i, move in enumerate(moves):
        if i in indices:
            pred = predict_one(board)
            comparisons.append({
                "ply": i + 1,
                "played": board.san(move),
                "played_uci": move.uci(),
                "matches_tal": pred.get("uci") == move.uci(),
                "tal_uci": pred.get("uci"),
                "source": pred.get("source"),
            })
        board.push(move)
    matches = sum(1 for c in comparisons if c["matches_tal"])
    return {
        "result": game.headers.get("Result", "*"),
        "plies": len(moves),
        "positions_reviewed": len(comparisons),
        "matches": matches,
        "match_rate": matches / len(comparisons) if comparisons else 0.0,
        "review": comparisons,
    }
