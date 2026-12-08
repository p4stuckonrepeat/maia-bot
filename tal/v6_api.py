"""Tal v6 live API — stateful practice + analysis.

Backends (see tal/V6_INTEGRATION.md):
  maia_v2_style  — default. Maia-3 + Tal v2 checkpoint + classical/tal_plan reweighting.
  dsc_adapter    — research path. Requires verified DSC-150M assets + approved adapter.
                   Refuses to start if assets/adapter are missing (no silent fallback).

Promotion of research adapters into production requires the gates in V6_INTEGRATION.md.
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
from bot.book import key
from bot.style import classical_score, tal_plan_score

# ---------------------------------------------------------------------------
# Backend selection
# ---------------------------------------------------------------------------
BACKEND = os.environ.get("TAL_BACKEND", "maia_v2_style").strip().lower()
ALLOWED_BACKENDS = {"maia_v2_style", "dsc_adapter"}
if BACKEND not in ALLOWED_BACKENDS:
    raise RuntimeError(f"TAL_BACKEND must be one of {sorted(ALLOWED_BACKENDS)}, got {BACKEND!r}")

ADAPTER_LOADED = False
MODEL_LABEL = ""
PROMOTION_STATUS = "production"
model = None  # Maia path
_dsc_policy = None  # DSC path

if BACKEND == "maia_v2_style":
    from bot.engine import Maia

    checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "candidate.pt"))
    if not checkpoint.is_file():
        raise RuntimeError("Tal checkpoint missing (set TAL_CHECKPOINT)")
    model = Maia("maia3-79m", str(checkpoint))
    MODEL_LABEL = "tal-v2-blocks-2 + classical/tal_plan style (v6 spirit)"
    PROMOTION_STATUS = "production"
    ADAPTER_LOADED = False
elif BACKEND == "dsc_adapter":
    # Hard requirements: no silent fallback to Maia.
    assets_dir = Path(os.environ.get("TAL_ASSETS", ""))
    adapter_path = Path(os.environ.get("TAL_ADAPTER", ""))
    if not assets_dir.is_dir():
        raise RuntimeError(
            "TAL_BACKEND=dsc_adapter requires TAL_ASSETS (verified DSC-150M directory). "
            "See tal/V6_INTEGRATION.md."
        )
    if not adapter_path.is_file():
        raise RuntimeError(
            "TAL_BACKEND=dsc_adapter requires TAL_ADAPTER (approved release artifact). "
            "The offline pilot is not production-approved. See tal/V6_INTEGRATION.md."
        )
    # Import research-side loader only when explicitly requested.
    # This keeps the default Maia path free of DSC dependencies.
    try:
        from server import FrozenPolicy  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "dsc_adapter backend requires the DSC standalone stack (server.FrozenPolicy). "
            "Merge/port from tal-v6-strategic-cognition before enabling."
        ) from exc

    threads = int(os.environ.get("TAL_THREADS", "2"))
    base = FrozenPolicy(assets_dir, threads)
    # Load approved adapter on top of frozen foundation when format is known.
    # Until a released adapter schema is fixed, refuse rather than half-load.
    adapter_meta = {}
    try:
        import torch

        blob = torch.load(adapter_path, map_location="cpu", weights_only=False)
        if not isinstance(blob, dict) or "lora" not in blob:
            raise ValueError("adapter artifact must contain a 'lora' state dict (approved release format)")
        # Apply LoRA residuals to final block(s) matching research.v6_internal layout.
        rank = int(blob.get("rank", 4))
        depth = int(blob.get("depth", 1))
        net = base.model.model
        from torch import nn

        class LoRA(nn.Module):
            def __init__(self, base_linear, rank_n):
                super().__init__()
                self.base = base_linear
                self.a = nn.Linear(base_linear.in_features, rank_n, bias=False)
                self.b = nn.Linear(rank_n, base_linear.out_features, bias=False)
                nn.init.zeros_(self.b.weight)

            def forward(self, x):
                return self.base(x) + self.b(self.a(x))

        for block in net.blocks[-depth:]:
            for name in ("qkv", "proj", "fc1", "fc2"):
                setattr(block, name, LoRA(getattr(block, name), rank))
        missing, unexpected = net.load_state_dict(blob["lora"], strict=False)
        # Only trainable LoRA params should be present; unexpected keys are fatal.
        if unexpected:
            raise RuntimeError(f"adapter has unexpected keys: {sorted(unexpected)[:8]}")
        net.eval()
        adapter_meta = {"rank": rank, "depth": depth, "train_fingerprint": blob.get("train_fingerprint")}
    except Exception as exc:
        raise RuntimeError(f"failed to load approved adapter {adapter_path}: {exc}") from exc

    _dsc_policy = base
    MODEL_LABEL = f"dsc-150m + approved LoRA adapter (rank={adapter_meta.get('rank')}, depth={adapter_meta.get('depth')})"
    PROMOTION_STATUS = "production"  # only reachable with approved artifact
    ADAPTER_LOADED = True

book = json.loads(Path("book-tal.json").read_text())

# v6-ish defaults for Maia path
DEFAULT_CFG = {"elo": 2800, "oppo_elo": 2600, "temperature": 0.85, "top_p": 0.9}
STYLE_STRENGTH = float(os.environ.get("TAL_STYLE_STRENGTH", "1.2"))
STYLE_CANDIDATES = int(os.environ.get("TAL_STYLE_CANDIDATES", "8"))
AGGRESSION = float(os.environ.get("TAL_AGGRESSION", "1.4"))

API_KEY = os.environ.get("TAL_API_KEY") or os.environ.get("API_KEY") or ""


def require_auth(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    authorization: str | None = Header(default=None),
):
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
    if BACKEND != "maia_v2_style":
        raise RuntimeError("choose_raw is Maia-only")
    if not INFERENCE_SEM.acquire(timeout=180):
        raise HTTPException(503, "Inference capacity reached")
    try:
        sampled, top, _ = model.choose(board, cfg, candidates=candidates)
        return sampled, top
    finally:
        INFERENCE_SEM.release()


def style_pick(
    board: chess.Board, top: list, strength: float = STYLE_STRENGTH
) -> tuple[chess.Move, float | None, str]:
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
        style = st + AGGRESSION * 0.35 * plan
        weight = p * math.exp(strength * style)
        scored.append((weight, m, p))
    if not scored:
        best = max(top, key=lambda x: x["policy"])
        return best["move"], float(best["policy"]), "TAL_MODEL"
    total = sum(w for w, _, _ in scored)
    r = random.random() * total
    acc = 0.0
    for w, m, p in scored:
        acc += w
        if r <= acc:
            return m, p, "TAL_MODEL+STYLE"
    return scored[-1][1], scored[-1][2], "TAL_MODEL+STYLE"


def dsc_choose(board: chess.Board) -> tuple[chess.Move, str, float | None]:
    if not INFERENCE_SEM.acquire(timeout=180):
        raise HTTPException(503, "Inference capacity reached")
    try:
        uci = _dsc_policy(board)
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            raise HTTPException(503, "DSC adapter returned illegal move")
        return move, "DSC_ADAPTER", None
    finally:
        INFERENCE_SEM.release()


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
    version="6.1.0",
    description=(
        "Stateful Tal API. Default backend is Maia-v2 + style. "
        "Optional dsc_adapter backend requires approved research artifacts. "
        "See tal/V6_INTEGRATION.md."
    ),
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
        "api_version": "6.1.0",
        "backend": BACKEND,
        "style": "classical+tal_plan" if BACKEND == "maia_v2_style" else "dsc_adapter",
    }


def _book_or_policy_move(board: chess.Board, strength: str) -> tuple[chess.Move, str, float | None]:
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(legal[u], n) for u, n in entries.items() if u in legal and n > 0]
    if recorded and board.fullmove_number <= 12:
        move = random.choices([m for m, n in recorded], weights=[n for m, n in recorded])[0]
        return move, "BOOK", None

    if BACKEND == "dsc_adapter":
        return dsc_choose(board)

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
    move, source, policy = _book_or_policy_move(board, game["strength"])
    reply = {"san": board.san(move), "uci": move.uci(), "source": source, "policy": policy, "by": "tal"}
    board.push(move)
    game.setdefault("history", []).append(reply)
    return reply


def predict_one(board: chess.Board) -> dict:
    if board.is_game_over():
        return {"best": None, "uci": None, "source": "END"}
    entries = book["white" if board.turn else "black"].get(key(board), {})
    legal = {m.uci(): m for m in board.legal_moves}
    recorded = [(u, n) for u, n in entries.items() if u in legal]
    if recorded:
        u, n = max(recorded, key=lambda x: (x[1], x[0]))
        return {"best": board.san(legal[u]), "uci": u, "source": "BOOK", "count": n}

    if BACKEND == "dsc_adapter":
        move, src, policy = dsc_choose(board)
        return {"best": board.san(move), "uci": move.uci(), "source": src, "policy": policy}

    _, top = choose_raw(board, DEFAULT_CFG, candidates=STYLE_CANDIDATES)
    move, policy, src = style_pick(board, top)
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
        "api_version": "6.1.0",
        "architecture": "stateful-session",
        "backend": BACKEND,
        "model": MODEL_LABEL,
        "adapter_loaded": ADAPTER_LOADED,
        "promotion_status": PROMOTION_STATUS,
        "auth": bool(API_KEY),
        "active_sessions": n,
        "session_ttl_s": SESSION_TTL,
        "practice": "POST /practice/new and /practice/move",
        "study": "POST /study",
        "analysis": "GET /analyze?fen=...; POST /analyze",
        "style_strength": STYLE_STRENGTH if BACKEND == "maia_v2_style" else None,
        "aggression": AGGRESSION if BACKEND == "maia_v2_style" else None,
        "integration": "tal/V6_INTEGRATION.md",
    }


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
    if not getattr(request, "pgn", None):
        raise HTTPException(400, "Provide pgn")

    stream = io.StringIO(request.pgn)
    try:
        game = chess.pgn.read_game(stream)
        if game is None or game.errors or chess.pgn.read_game(stream) is not None:
            raise ValueError("Provide one valid PGN game")
        board = game.board()
        moves = list(game.mainline_moves())
        if not board.is_valid() or not 1 <= len(moves) <= 400:
            raise ValueError("Invalid game or unsupported game length")
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))

    count = min(request.max_positions, len(moves))
    indices = {i * len(moves) // count for i in range(count)}
    comparisons = []
    for i, move in enumerate(moves):
        if i in indices:
            prediction = predict_one(board)
            comparisons.append(
                {
                    "ply": i + 1,
                    "played": board.san(move),
                    "matches_tal": prediction.get("uci") == move.uci(),
                    "source": prediction.get("source"),
                }
            )
        board.push(move)
    matches = sum(1 for item in comparisons if item["matches_tal"])
    return {
        "result": game.headers.get("Result", "*"),
        "plies": len(moves),
        "positions_reviewed": len(comparisons),
        "matches": matches,
        "match_rate": matches / len(comparisons) if comparisons else 0.0,
        "review": comparisons,
        "backend": BACKEND,
    }
