"""Tal v6 live API — v2 practice paths, v6-style move selection.

Based on live-tal-v6 bot ideas:
  - Maia policy + classical positional style reweighting
  - Tal-flavored aggression (higher temperature, book early)
  - Stateful sessions with server-side validation

Checkpoint: same Tal v2 line unless TAL_CHECKPOINT points elsewhere.
"""
from __future__ import annotations

import io
import json
import math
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
from bot.style import classical_score, tal_plan_score

checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "candidate.pt"))
if not checkpoint.is_file():
    raise RuntimeError("Tal checkpoint missing (set TAL_CHECKPOINT)")
model = Maia("maia3-79m", str(checkpoint))
book = json.loads(Path("book-tal.json").read_text())

# v6-ish defaults: a bit sharper / more human variety than pure argmax
DEFAULT_CFG = {"elo": 2800, "oppo_elo": 2600, "temperature": 0.85, "top_p": 0.9}
STYLE_STRENGTH = float(os.environ.get("TAL_STYLE_STRENGTH", "1.2"))
STYLE_CANDIDATES = int(os.environ.get("TAL_STYLE_CANDIDATES", "8"))
AGGRESSION = float(os.environ.get("TAL_AGGRESSION", "1.4"))  # boosts sacrifice-ish / king-pressure plans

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

def choose_raw(board: chess.Board, cfg: dict, candidates: int = 8):
    if not INFERENCE_SEM.acquire(timeout=180):
        raise HTTPException(503, "Inference capacity reached")
    try:
        sampled, top, _ = model.choose(board, cfg, candidates=candidates)
        return sampled, top
    finally:
        INFERENCE_SEM.release()

def style_pick(board: chess.Board, top: list, strength: float = STYLE_STRENGTH, *, completed_review: bool = False) -> tuple[chess.Move, float | None, str]:
    """Reweight Maia candidates with classical style + Tal plan pressure (v6 spirit)."""
    if not top:
        raise HTTPException(503, "No model candidates")
    legal = set(board.legal_moves)
    scored = []
    for c in top:
        m = c["move"]
        if m not in legal:
            continue
        p = float(c["policy"]) + 1e-9
        try:
            st = classical_score(board, m)
        except Exception:
            st = 0.0
        try:
            plan = tal_plan_score(board, m)
        except Exception:
            plan = 0.0
        # aggression amplifies king-pressure / break plans without inventing unnatural moves
        style = st + AGGRESSION * 0.35 * plan
        weight = p * math.exp(strength * style)
        scored.append((weight, m, p))
    if not scored:
        if completed_review:
            raise HTTPException(503, "No legal review candidates")
        best = max(top, key=lambda x: x["policy"])
        return best["move"], float(best["policy"]), "TAL_MODEL"
    if completed_review:
        # Preserve the validated historical-review scoring rule and use a
        # deterministic primary recommendation. Practice sampling is unchanged.
        if any(not math.isfinite(w) or w <= 0 for w, _, _ in scored):
            raise HTTPException(503, "Invalid review weights")
        if len({m.uci() for _, m, _ in scored}) != len(scored):
            raise HTTPException(503, "Duplicate review candidate")
        _, m, p = min(scored, key=lambda x: (-x[0], x[1].uci()))
        return m, p, "TAL_MODEL+STYLE"
    total = sum(w for w, _, _ in scored)
    r = random.random() * total
    acc = 0.0
    for w, m, p in scored:
        acc += w
        if r <= acc:
            return m, p, "TAL_MODEL+STYLE"
    return scored[-1][1], scored[-1][2], "TAL_MODEL+STYLE"

SESSION_TTL = int(os.environ.get("TAL_SESSION_TTL", "7200"))
SESSION_MAX = int(os.environ.get("TAL_SESSION_MAX", "256"))
STRENGTH_ELO = {"club": 1800, "advanced": 2200, "master": 2800}

sessions: dict[str, dict] = {}
sessions_lock = threading.Lock()

def _purge_expired():
    now = time.monotonic()
    dead = [sid for sid, s in sessions.items() if now - s["updated"] > SESSION_TTL]
    for sid in dead:
        sessions.pop(sid, None)
        rate_buckets.pop(sid, None)

app = FastAPI(
    title="Tal v6 live API",
    version="6.0.1",
    description="Stateful Tal API with v6-style classical+Tal plan reweighting. v2 practice paths.",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-API-Key", "Authorization"],
)

class PracticeStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["white", "black"] = "white"
    strength: Literal["club", "advanced", "master"] = "advanced"

class PracticeMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game_id: str = Field(min_length=16, max_length=64)
    move: str = Field(min_length=4, max_length=5)

class StudyPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(default=chess.STARTING_FEN, max_length=150)
    moves: list[str] = Field(default_factory=list, max_length=300)

class CompletedGame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pgn: str = Field(min_length=1, max_length=40000)
    max_positions: int = Field(default=8, ge=1, le=32)

def practice_state(gid: str, game: dict, reply: dict | None = None) -> dict:
    board: chess.Board = game["board"]
    done = board.is_game_over(claim_draw=True) or len(board.move_stack) >= 300
    result = (
        board.result(claim_draw=True)
        if board.is_game_over(claim_draw=True)
        else ("1/2-1/2" if done else "*")
    )
    return {
        "game_id": gid,
        "session_id": gid,
        "fen": board.fen(),
        "moves": [m.uci() for m in board.move_stack],
        "history": game.get("history", []),
        "tal_move": reply,
        "strength": game["strength"],
        "conditioning_elo": STRENGTH_ELO[game["strength"]],
        "human_side": "white" if game["human"] else "black",
        "done": done,
        "result": result,
        "api_version": "6.0.1",
        "style": "classical+tal_plan",
    }

def _book_or_style_move(board: chess.Board, strength: str) -> tuple[chess.Move, str, float | None]:
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(legal[u], n) for u, n in entries.items() if u in legal and n > 0]
    # Tal book early (v6 sharp openings)
    if recorded and board.fullmove_number <= 12:
        move = random.choices([m for m, n in recorded], weights=[n for m, n in recorded])[0]
        return move, "BOOK", None
    elo = STRENGTH_ELO[strength]
    cfg = {"elo": elo, "oppo_elo": elo, "temperature": 0.85, "top_p": 0.9}
    _, top = choose_raw(board, cfg, candidates=STYLE_CANDIDATES)
    move, policy, src = style_pick(board, top)
    if move not in board.legal_moves:
        raise HTTPException(503, "Model returned an illegal move")
    return move, src, policy

def practice_reply(game: dict) -> dict | None:
    board: chess.Board = game["board"]
    if board.is_game_over(claim_draw=True) or len(board.move_stack) >= 300:
        return None
    if board.turn == game["human"]:
        raise RuntimeError("Not Tal's turn")
    move, source, policy = _book_or_style_move(board, game["strength"])
    reply = {"san": board.san(move), "uci": move.uci(), "source": source, "policy": policy, "by": "tal"}
    board.push(move)
    game.setdefault("history", []).append(reply)
    return reply

def predict_one(board: chess.Board, *, completed_review: bool = False) -> dict:
    if board.is_game_over():
        return {"best": None, "uci": None, "source": "END"}
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(u, n) for u, n in entries.items() if u in legal and (not completed_review or n > 0)]
    if recorded:
        u, n = (min(recorded, key=lambda x: (-x[1], x[0])) if completed_review
                else max(recorded, key=lambda x: (x[1], x[0])))
        return {"best": board.san(legal[u]), "uci": u, "source": "BOOK", "count": n}
    _, top = choose_raw(board, DEFAULT_CFG, candidates=STYLE_CANDIDATES)
    move, policy, src = style_pick(board, top, completed_review=completed_review)
    return {
        "best": board.san(move),
        "uci": move.uci(),
        "source": src,
        "policy": policy,
        "candidates": [{"uci": c["move"].uci(), "policy": float(c["policy"])} for c in top],
    }

@app.get("/")
@app.get("/health")
def health():
    with sessions_lock:
        n = len(sessions)
    return {
        "ok": True,
        "api_version": "6.0.1",
        "architecture": "stateful-session",
        "model": "tal-v2-blocks-2 + classical/tal_plan style (v6 spirit)",
        "auth": bool(API_KEY),
        "active_sessions": n,
        "session_ttl_s": SESSION_TTL,
        "practice": "POST /practice/new and /practice/move",
        "study": "POST /study",
        "analysis": "GET /analyze?fen=...; POST /analyze",
        "completed_review": "POST /review (also POST /analyze with PGN)",
        "style_strength": STYLE_STRENGTH,
        "aggression": AGGRESSION,
    }

@app.get("/healthz")
def liveness():
    return {"status": "ok"}


@app.get("/readyz")
def readiness():
    # The checkpoint and opening book are loaded before the app is created.
    return {"status": "ready", "api_version": "6.0.1"}


@app.post("/practice/new", dependencies=[Depends(require_auth)])
def practice_new(request: PracticeStart):
    with sessions_lock:
        _purge_expired()
        if len(sessions) >= SESSION_MAX:
            raise HTTPException(503, "Practice capacity reached")
        gid = secrets.token_urlsafe(24)
        game = {
            "board": chess.Board(),
            "human": request.side == "white",
            "strength": request.strength,
            "history": [],
            "updated": time.monotonic(),
            "created": time.monotonic(),
            "busy": False,
        }
        sessions[gid] = game

    reply = None
    if not game["human"]:
        try:
            with sessions_lock:
                game["busy"] = True
            try:
                reply = practice_reply(game)
            finally:
                with sessions_lock:
                    game["busy"] = False
                    game["updated"] = time.monotonic()
        except Exception:
            with sessions_lock:
                sessions.pop(gid, None)
            raise
    return practice_state(gid, game, reply)

@app.post("/practice/move", dependencies=[Depends(require_auth)])
def practice_move(request: PracticeMove):
    check_rate(request.game_id)
    with sessions_lock:
        _purge_expired()
        game = sessions.get(request.game_id)
        if game is None:
            raise HTTPException(404, "Practice game expired or not found")
        if game.get("busy"):
            raise HTTPException(409, "Session busy")
        b: chess.Board = game["board"]
        if b.is_game_over(claim_draw=True) or len(b.move_stack) >= 300 or b.turn != game["human"]:
            raise HTTPException(409, "Practice game ended or wrong turn")
        try:
            move = b.parse_uci(request.move)
        except ValueError as exc:
            raise HTTPException(400, "Illegal practice move") from exc
        if move not in b.legal_moves:
            raise HTTPException(400, "Illegal practice move")
        san = b.san(move)
        b.push(move)
        game.setdefault("history", []).append(
            {"san": san, "uci": move.uci(), "source": "HUMAN", "by": "human"}
        )
        game["busy"] = True
        game["updated"] = time.monotonic()

    reply = None
    try:
        reply = practice_reply(game)
    except Exception:
        with sessions_lock:
            b.pop()
            if game.get("history"):
                game["history"].pop()
            game["busy"] = False
            game["updated"] = time.monotonic()
        raise
    finally:
        with sessions_lock:
            game["busy"] = False
            game["updated"] = time.monotonic()
    return practice_state(request.game_id, game, reply)

@app.post("/session", dependencies=[Depends(require_auth)])
def session_new(request: PracticeStart):
    return practice_new(request)

@app.post("/session/{session_id}/move", dependencies=[Depends(require_auth)])
def session_move(session_id: str, body: dict):
    move = body.get("move") if isinstance(body, dict) else None
    if not move:
        raise HTTPException(400, "move required")
    return practice_move(PracticeMove(game_id=session_id, move=move))

@app.get("/session/{session_id}", dependencies=[Depends(require_auth)])
def session_get(session_id: str):
    with sessions_lock:
        _purge_expired()
        game = sessions.get(session_id)
        if game is None:
            raise HTTPException(404, "Session not found or expired")
        game["updated"] = time.monotonic()
    return practice_state(session_id, game)

@app.post("/study", dependencies=[Depends(require_auth)])
def study(position: StudyPosition):
    try:
        board = chess.Board(position.fen)
        if not board.is_valid():
            raise ValueError("Invalid position")
        for uci in position.moves:
            board.push_uci(uci)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return predict_one(board)

@app.get("/analyze", dependencies=[Depends(require_auth)])
def analyze_position(fen: str = chess.STARTING_FEN):
    return study(StudyPosition(fen=fen))

@app.post("/analyze", dependencies=[Depends(require_auth)])
def analyze(request: CompletedGame | StudyPosition):
    if isinstance(request, StudyPosition):
        return study(request)
    return review_completed(request)


class CompletedPGNBuilder(chess.pgn.GameBuilder):
    """Keep the mainline result marker separate from the header."""
    def begin_game(self):
        super().begin_game()
        self.movetext_result = None

    def visit_result(self, result):
        self.movetext_result = result
        super().visit_result(result)

    def result(self):
        return super().result(), self.movetext_result


@app.post("/review", dependencies=[Depends(require_auth)])
def review_completed(request: CompletedGame):
    stream = io.StringIO(request.pgn)
    try:
        parsed = chess.pgn.read_game(stream, Visitor=CompletedPGNBuilder)
        game, movetext_result = parsed if parsed is not None else (None, None)
        if game is None or game.errors or chess.pgn.read_game(stream) is not None:
            raise ValueError("Provide one valid PGN game")
        board = game.board()
        moves = list(game.mainline_moves())
        if not board.is_valid() or not 1 <= len(moves) <= 400:
            raise ValueError("Invalid game or unsupported game length")
        result = game.headers.get("Result", "*")
        if result not in {"1-0", "0-1", "1/2-1/2"}:
            raise ValueError("A completed game result is required")
        if movetext_result is not None and movetext_result != result:
            raise ValueError("PGN header and movetext result disagree")
        final_board = game.end().board()
        outcome = final_board.outcome(claim_draw=False)
        if outcome is not None and outcome.result() != result:
            raise ValueError("PGN result contradicts the terminal position")
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))

    count = min(request.max_positions, len(moves))
    indices = {i * len(moves) // count for i in range(count)}
    comparisons = []
    for i, move in enumerate(moves):
        if i in indices:
            # Full causal board stack reconstructed from the completed PGN.
            prediction = predict_one(board, completed_review=True)
            comparisons.append({
                "ply": i + 1,
                "played": board.san(move),
                "matches_tal": prediction.get("uci") == move.uci(),
                "source": prediction.get("source"),
            })
        board.push(move)
    matches = sum(1 for item in comparisons if item["matches_tal"])
    return {
        "result": game.headers.get("Result", "*"),
        "plies": len(moves),
        "positions_reviewed": len(comparisons),
        "review_policy": "deterministic_completed_game",
        "matches": matches,
        "match_rate": matches / len(comparisons) if comparisons else 0.0,
        "review": comparisons,
    }
