"""Tal v2 hosted study API. No browser game integration."""
import io
import json
import chess.pgn
import os
from pathlib import Path
import chess
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from bot.engine import Maia
from bot.book import key

checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "candidate.pt"))
if not checkpoint.is_file():
    raise RuntimeError("Winning Tal v2 checkpoint missing")
model = Maia("maia3-79m", str(checkpoint))
book = json.loads(Path("book-tal.json").read_text())
cfg = {"elo":2600,"oppo_elo":2600,"temperature":0.6,"top_p":1.0}
app = FastAPI(title="Tal v2 study API", version="2.1")
# Public, unauthenticated study API; permit browser-based study clients.
app.add_middleware(CORSMiddleware, allow_origins=["*"],
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["Content-Type"])

class StudyPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(default=chess.STARTING_FEN, max_length=150)
    moves: list[str] = Field(default_factory=list, max_length=300)

@app.get("/")
@app.get("/health")
def health():
    return {"ok":True,"model":"tal-v2-blocks-2","checkpoint_run":47687974117,
            "book":"book-tal.json","mode":"standalone study and permitted practice","analysis":"GET /analyze?fen=...; POST /analyze (PGN or study position)"}

@app.post("/study")
def study(position: StudyPosition):
    try:
        board = chess.Board(position.fen)
        if not board.is_valid():
            raise ValueError("Invalid position")
        for uci in position.moves:
            board.push_uci(uci)
    except ValueError as exc:
        raise HTTPException(400,str(exc))
    if board.is_game_over():
        return {"best":None,"source":"END"}
    entries = book["white" if board.turn else "black"].get(key(board),{})
    legal = {m.uci():m for m in board.legal_moves}
    recorded = [(u,n) for u,n in entries.items() if u in legal]
    if recorded:
        u,n = max(recorded,key=lambda x:(x[1],x[0]))
        return {"best":board.san(legal[u]),"uci":u,"source":"BOOK","count":n}
    _,top,_ = model.choose(board,cfg,candidates=5)
    if not top:
        raise HTTPException(503,"No model candidates")
    best=max(top,key=lambda x:x["policy"])
    return {"best":board.san(best["move"]),"uci":best["move"].uci(),
            "source":"TAL_MODEL","policy":float(best["policy"]),
            "candidates":[{"uci":c["move"].uci(),"policy":float(c["policy"])} for c in top]}


class CompletedGame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pgn: str = Field(min_length=1, max_length=40000)
    max_positions: int = Field(default=8, ge=1, le=16)

@app.get("/analyze")
def analyze_position(fen: str = chess.STARTING_FEN):
    """Legacy single-position route for standalone study and permitted practice."""
    return study(StudyPosition(fen=fen))


@app.post("/analyze")
def analyze(request: CompletedGame | StudyPosition):
    """Accept completed PGNs or explicit study positions."""
    if isinstance(request, CompletedGame):
        return analyze_completed_game(request)
    return study(request)


def analyze_completed_game(request: CompletedGame):
    """Compare moves actually played in one completed game to the Tal model."""
    stream = io.StringIO(request.pgn)
    try:
        game = chess.pgn.read_game(stream)
        if game is None or game.errors or chess.pgn.read_game(stream) is not None:
            raise ValueError("Provide one valid PGN game")
        if game.headers.get("Result") not in {"1-0", "0-1", "1/2-1/2"}:
            raise ValueError("A completed game result is required")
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
            prediction = study(StudyPosition(fen=board.fen()))
            comparisons.append({
                "ply": i + 1,
                "played": board.san(move),
                "matches_tal": prediction.get("uci") == move.uci(),
                "source": prediction["source"],
            })
        board.push(move)
    matches = sum(item["matches_tal"] for item in comparisons)
    return {"result": game.headers["Result"], "plies": len(moves),
            "positions_reviewed": len(comparisons), "matches": matches,
            "match_rate": matches / len(comparisons), "review": comparisons}
