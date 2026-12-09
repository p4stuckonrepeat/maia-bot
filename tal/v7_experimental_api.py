"""Tal v7.1 adaptive experimental opponent: practice sessions, position analyze, completed review."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
import io, os, secrets, threading, time
from pathlib import Path
from typing import Literal
import chess
import chess.pgn
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from research.v6_independent.adaptive_horizon import load_practice

VERSION = "7.1.0-adaptive-experimental"
MODEL = "ChessDS DSC-150M v1 / Tal historical book + adaptive 2/4/6-ply"
TTL = 7200
MAX_SESSIONS = 16
MAX_PLIES = 300
RATE_LIMIT = 40


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["white", "black"] = "white"
    strength: Literal["advanced"] = "advanced"


class Move(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game_id: str = Field(min_length=16, max_length=64)
    move: str = Field(min_length=4, max_length=5)


class SessionMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    move: str = Field(min_length=4, max_length=5)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pgn: str = Field(min_length=1, max_length=40000)
    max_positions: int = Field(default=4, ge=1, le=8)


class CompletedGame(Review):
    """v4-style analyze request; retain the bounded v7.1 review budget."""
    max_positions: int = Field(default=8, ge=1, le=8)


class StudyPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(default=chess.STARTING_FEN, max_length=150)
    moves: list[str] = Field(default_factory=list, max_length=300)


@dataclass
class Session:
    board: chess.Board = field(default_factory=chess.Board)
    human: bool = chess.WHITE
    history: list = field(default_factory=list)
    updated: float = field(default_factory=time.monotonic)
    busy: bool = False


class CompletedBuilder(chess.pgn.GameBuilder):
    def begin_game(self):
        super().begin_game()
        self.marker = None

    def visit_result(self, result):
        self.marker = result
        super().visit_result(result)

    def result(self):
        return super().result(), self.marker


def completed_game(pgn):
    stream = io.StringIO(pgn)
    parsed = chess.pgn.read_game(stream, Visitor=CompletedBuilder)
    if parsed is None:
        raise ValueError("Provide one completed PGN")
    game, marker = parsed
    if game.errors or chess.pgn.read_game(stream) is not None:
        raise ValueError("Provide exactly one valid completed PGN")
    b = game.board()
    moves = list(game.mainline_moves())
    result = game.headers.get("Result", "*")
    if type(b) is not chess.Board or b.fen() != chess.STARTING_FEN or b.chess960 or not 1 <= len(moves) <= 400:
        raise ValueError("Only standard-start completed chess games are supported")
    if result not in {"1-0", "0-1", "1/2-1/2"} or marker != result:
        raise ValueError("A consistent completed-game result is required")
    for m in moves:
        if b.is_game_over(claim_draw=False) or m not in b.legal_moves:
            raise ValueError("Invalid game history")
        b.push(m)
    end = b.outcome(claim_draw=False)
    if end is not None and end.result() != result:
        raise ValueError("Result contradicts the terminal position")
    return moves, result


def create_app(policy, api_key):
    if not api_key or len(api_key) < 16:
        raise RuntimeError("Set TAL_API_KEY (at least 16 characters)")
    app = FastAPI(
        title="Tal v7.1 Adaptive Practice",
        version=VERSION,
        description="Private practice, position analyze, and aggregate completed-game review",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-API-Key", "Authorization"],
    )
    sessions = {}
    state_lock = threading.RLock()
    infer_lock = threading.Lock()
    rates = deque()
    rate_lock = threading.Lock()

    def auth(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        authorization: str | None = Header(default=None),
    ):
        token = (x_api_key or "").strip() or (
            authorization[7:].strip()
            if authorization and authorization.lower().startswith("bearer ")
            else ""
        )
        if not token or not secrets.compare_digest(token, api_key):
            raise HTTPException(401, "Invalid or missing API key")

    def limit():
        now = time.monotonic()
        with rate_lock:
            while rates and now - rates[0] >= 60:
                rates.popleft()
            if len(rates) >= RATE_LIMIT:
                raise HTTPException(429, "Rate limit exceeded")
            rates.append(now)

    def purge():
        now = time.monotonic()
        for gid, s in list(sessions.items()):
            if not s.busy and now - s.updated > TTL:
                del sessions[gid]

    def snapshot(gid, s, reply=None):
        b = s.board
        end = b.outcome(claim_draw=True)
        return {
            "game_id": gid,
            "session_id": gid,
            "fen": b.fen(),
            "moves": [m.uci() for m in b.move_stack],
            "history": list(s.history),
            "tal_move": reply,
            "strength": "advanced",
            "conditioning_elo": None,  # fixed-strength DSC has no Maia Elo conditioning
            "human_side": "white" if s.human else "black",
            "done": end is not None or b.ply() >= MAX_PLIES,
            "result": end.result() if end is not None else ("1/2-1/2" if b.ply() >= MAX_PLIES else "*"),
            "api_version": VERSION,
            "style": "tal-book-adaptive",
        }

    def choose(b):
        if not infer_lock.acquire(timeout=180):
            raise HTTPException(503, "Inference busy")
        try:
            u = policy(b)
            m = b.parse_uci(u)
            if m not in b.legal_moves:
                raise ValueError("illegal opponent move")
            return m, getattr(policy, "last_source", "DSC_ADAPTIVE")
        except Exception as exc:
            raise HTTPException(503, "Experimental opponent could not complete its turn") from exc
        finally:
            infer_lock.release()

    def reply(b, human, history):
        if b.is_game_over(claim_draw=True) or b.ply() >= MAX_PLIES:
            return None
        if b.turn == human:
            raise HTTPException(409, "Not the opponent's turn")
        m, source = choose(b)
        row = {"san": b.san(m), "uci": m.uci(), "source": source, "policy": None, "by": "tal"}
        b.push(m)
        history.append(row)
        return row

    def predict_position(fen: str, moves: list[str] | None = None):
        try:
            board = chess.Board(fen)
            if not board.is_valid():
                raise ValueError("Invalid position")
            for uci in moves or []:
                board.push_uci(uci)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        if board.is_game_over(claim_draw=True):
            return {"best": None, "uci": None, "source": "END", "api_version": VERSION}
        m, source = choose(board)
        return {
            "best": board.san(m),
            "uci": m.uci(),
            "source": source,
            "api_version": VERSION,
            "style": "tal-book-adaptive",
        }

    @app.get("/")
    @app.get("/health")
    def health():
        with state_lock:
            purge()
            count = len(sessions)
        return {
            "ok": True,
            "api_version": VERSION,
            "architecture": "stateful-session",
            "model": MODEL,
            "auth": True,
            "active_sessions": count,
            "session_ttl_s": TTL,
            "practice": "POST /practice/new and /practice/move",
            "study": "POST /study",
            "analysis": "GET /analyze?fen=...; POST /analyze (fen or PGN)",
            "completed_review": "POST /review (also POST /analyze with PGN)",
            "reasoning_plies": 2,
            "maximum_reasoning_plies": 6,
            "opening_book": "historical Tal, first 12 moves",
            "qualification": "experimental",
            "fixed_strength": True,
            "external_game_analysis": True,
        }

    @app.get("/healthz")
    def live():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        return {"status": "ready", "api_version": VERSION}

    @app.post("/practice/new", dependencies=[Depends(auth)])
    @app.post("/session", dependencies=[Depends(auth)])
    def new(req: Start):
        limit()
        s = Session(human=req.side == "white", busy=True)
        gid = secrets.token_urlsafe(24)
        with state_lock:
            purge()
            if len(sessions) >= MAX_SESSIONS:
                raise HTTPException(503, "Practice capacity reached")
            sessions[gid] = s
        try:
            r = reply(s.board, s.human, s.history) if not s.human else None
            with state_lock:
                s.busy = False
                s.updated = time.monotonic()
                return snapshot(gid, s, r)
        except Exception:
            with state_lock:
                sessions.pop(gid, None)
            raise

    @app.post("/practice/move", dependencies=[Depends(auth)])
    def move(req: Move):
        limit()
        with state_lock:
            purge()
            s = sessions.get(req.game_id)
            if s is None:
                raise HTTPException(404, "Practice session expired or not found")
            if s.busy:
                raise HTTPException(409, "Session busy")
            if s.board.is_game_over(claim_draw=True) or s.board.ply() >= MAX_PLIES or s.board.turn != s.human:
                raise HTTPException(409, "Practice game ended or wrong turn")
            b = s.board.copy(stack=True)
            hist = list(s.history)
            try:
                m = b.parse_uci(req.move)
            except ValueError as exc:
                raise HTTPException(400, "Illegal practice move") from exc
            if m not in b.legal_moves:
                raise HTTPException(400, "Illegal practice move")
            hist.append({"san": b.san(m), "uci": m.uci(), "source": "HUMAN", "by": "human"})
            b.push(m)
            s.busy = True
        try:
            r = reply(b, s.human, hist)
            with state_lock:
                s.board = b
                s.history = hist
                s.updated = time.monotonic()
                return snapshot(req.game_id, s, r)
        finally:
            with state_lock:
                s.busy = False
                s.updated = time.monotonic()

    @app.post("/session/{session_id}/move", dependencies=[Depends(auth)])
    def session_move(session_id: str, req: SessionMove):
        if not 16 <= len(session_id) <= 64:
            raise HTTPException(404, "Session not found")
        return move(Move(game_id=session_id, move=req.move))

    @app.get("/session/{session_id}", dependencies=[Depends(auth)])
    def session_get(session_id: str):
        with state_lock:
            purge()
            s = sessions.get(session_id)
            if s is None:
                raise HTTPException(404, "Session not found or expired")
            if s.busy:
                raise HTTPException(409, "Session busy")
            s.updated = time.monotonic()
            return snapshot(session_id, s)

    @app.get("/analyze", dependencies=[Depends(auth)])
    def analyze_get(fen: str = Query(default=chess.STARTING_FEN, max_length=150)):
        limit()
        return predict_position(fen)

    @app.post("/study", dependencies=[Depends(auth)])
    def study(position: StudyPosition):
        limit()
        return predict_position(position.fen, position.moves)

    def review_game(req: Review, *, include_comparisons=False):
        limit()
        try:
            moves, result = completed_game(req.pgn)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, str(exc)) from exc
        b = chess.Board()
        count = min(len(moves), req.max_positions)
        indices = {i * len(moves) // count for i in range(count)}
        matches = 0
        reviewed = 0
        comparisons = []
        for i, m in enumerate(moves):
            if i in indices and not b.is_game_over(claim_draw=True):
                predicted, source = choose(b)
                matched = predicted == m
                matches += int(matched)
                reviewed += 1
                if include_comparisons:
                    comparisons.append({"ply": i + 1, "played": b.san(m),
                                        "matches_tal": matched, "source": source})
            b.push(m)
        response = {
            "result": result,
            "plies": len(moves),
            "positions_reviewed": reviewed,
            "review_policy": "deterministic_completed_game_aggregate",
            "matches": matches,
            "match_rate": matches / reviewed if reviewed else None,
            "api_version": VERSION,
        }

        if include_comparisons:
            response["review"] = comparisons
        return response

    @app.post("/review", dependencies=[Depends(auth)])
    def review_only(req: Review):
        return review_game(req)

    @app.post("/analyze", dependencies=[Depends(auth)])
    def analyze_post(body: CompletedGame | StudyPosition):
        """Use v4 typed request routing, with strict completed-game validation."""
        if isinstance(body, StudyPosition):
            return study(body)
        return review_game(body, include_comparisons=True)

    return app


def build():
    key = os.environ.get("TAL_API_KEY") or os.environ.get("API_KEY") or ""
    if len(key) < 16:
        raise RuntimeError("Configure TAL_API_KEY before starting")
    checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "dsc/dsc-150m-v1.safetensors"))
    return create_app(load_practice(checkpoint, threads=2), key)
