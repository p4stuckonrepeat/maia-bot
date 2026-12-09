"""Local-only Tal v7.2 FEN analysis for standalone study.

Run python -m tal.v72_local_study with TAL_API_KEY and TAL_CHECKPOINT set.
The hosted practice service and its external-position restrictions are unchanged.
"""
from __future__ import annotations

import ipaddress
import math
import os
from pathlib import Path
import secrets
import threading

import chess
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, ConfigDict, Field

from research.v6_independent.long_horizon import ranked, value
from tal.v72_practice_api import VERSION, load_practice


class StudyPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(default=chess.STARTING_FEN, min_length=1, max_length=160)
    moves: list[str] = Field(default_factory=list, max_length=300)


def create_app(policy, api_key):
    if not api_key or len(api_key) < 16:
        raise RuntimeError("Set TAL_API_KEY (at least 16 characters)")
    app = FastAPI(title="Tal v7.2 Local Study", docs_url=None,
                  redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    lock = threading.Lock()

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        from starlette.responses import JSONResponse
        try:
            local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
        except ValueError:
            local = False
        if not local or request.headers.get("origin") or any(
            h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host")
        ):
            return JSONResponse({"detail": "Local standalone study only"}, status_code=403)
        return await call_next(request)

    def auth(x_api_key: str | None = Header(default=None, alias="X-API-Key"),
             authorization: str | None = Header(default=None)):
        token = x_api_key or (
            authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
        )
        if not token or not secrets.compare_digest(token, api_key):
            raise HTTPException(401, "Invalid or missing API key")

    @app.get("/")
    @app.get("/health")
    def health():
        return {"ok": True, "api_version": VERSION, "mode": "local_study",
                "auth": True, "analysis": "GET /analyze?fen=...; POST /analyze",
                "study": "POST /study",
                "eval_type": "expected_score_side_to_move"}

    def analyze_position(response: Response, fen: str, moves: list[str]):
        response.headers["Cache-Control"] = "no-store"
        try:
            if len(fen.split()) != 6:
                raise ValueError("Provide all six FEN fields")
            board = chess.Board(fen)
            if not board.is_valid():
                raise ValueError("Invalid standard chess position")
            for uci in moves:
                if board.is_game_over(claim_draw=False):
                    raise ValueError("Moves after terminal position")
                board.push_uci(uci)
        except ValueError as exc:
            raise HTTPException(400, "Invalid standard chess FEN or move history") from exc
        if board.is_game_over(claim_draw=True):
            return {"best": None, "uci": None, "moves": [], "candidates": [],
                    "eval": value(board, board.turn, None), "source": "END",
                    "eval_type": "expected_score_side_to_move", "api_version": VERSION}
        if not lock.acquire(timeout=180):
            raise HTTPException(503, "Inference busy")
        try:
            weights = policy.weights(board)
            if (set(weights) != {m.uci() for m in board.legal_moves}
                or any(not math.isfinite(p) or p < 0 for p in weights.values())
                or abs(sum(weights.values()) - 1) > 2e-6):
                raise ValueError("Invalid adaptive move distribution")
            rows = [{"uci": u, "san": board.san(chess.Move.from_uci(u)),
                     "policy": float(weights[u])} for u in ranked(weights, 5)]
            pred = policy.predict([board])[0]
            score = value(board, board.turn, pred)
            return {"best": rows[0]["san"], "uci": rows[0]["uci"],
                    "moves": rows, "candidates": rows, "eval": score,
                    "eval_type": "expected_score_side_to_move",
                    "source": f"DSC_ADAPTIVE_{policy.last_depth}PLY",
                    "api_version": VERSION}
        except Exception as exc:
            raise HTTPException(503, "Local model inference failed") from exc
        finally:
            lock.release()

    @app.get("/analyze", dependencies=[Depends(auth)])
    def analyze(response: Response, fen: str = Query(default=chess.STARTING_FEN, min_length=1, max_length=160)):
        return analyze_position(response, fen, [])

    @app.post("/study", dependencies=[Depends(auth)])
    @app.post("/analyze", dependencies=[Depends(auth)])
    def study(position: StudyPosition, response: Response):
        return analyze_position(response, position.fen, position.moves)

    return app


def main():
    import uvicorn
    key = os.environ.get("TAL_API_KEY", "")
    if len(key) < 16:
        raise RuntimeError("Configure TAL_API_KEY before starting")
    checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "dsc/dsc-150m-v1.safetensors"))
    policy = load_practice(checkpoint, threads=2).adaptive
    uvicorn.run(create_app(policy, key), host="127.0.0.1",
                port=int(os.environ.get("TAL_STUDY_PORT", "8000")), proxy_headers=False)


if __name__ == "__main__":
    main()
