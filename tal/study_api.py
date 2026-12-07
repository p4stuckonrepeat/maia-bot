"""Tal v2 hosted study API. No browser game integration."""
import io
import json
import chess.pgn
import os
import random
import secrets
import threading
import time
from typing import Literal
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
app = FastAPI(title="Tal v2 study API", version="2.1.1")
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
            "api_version":"2.1.1","practice":"POST /practice/new and /practice/move","book":"book-tal.json","mode":"standalone study and permitted practice","analysis":"GET /analyze?fen=...; POST /analyze (PGN or study position)"}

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


# Standalone practice games. The board and turn are owned by this service;
# this route is not an alternate position-analysis or competitive-game overlay.
PRACTICE_STRENGTH = {"club":1800, "advanced":2200, "master":2600}
practice_games = {}
practice_lock = threading.Lock()
PRACTICE_TTL = 3600
PRACTICE_MAX = 128

class PracticeStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    side: Literal["white", "black"] = "white"
    strength: Literal["club", "advanced", "master"] = "advanced"

class PracticeMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game_id: str = Field(min_length=20,max_length=64)
    move: str = Field(min_length=4,max_length=5)

def practice_reply(game):
    board = game["board"]
    if board.is_game_over(claim_draw=True) or len(board.move_stack) >= 300:
        return None
    if board.turn == game["human"]:
        raise RuntimeError("Not Tal's turn")
    entries = book["white" if board.turn else "black"].get(key(board),{})
    legal = {m.uci():m for m in board.legal_moves}
    recorded = [(legal[u], n) for u,n in entries.items() if u in legal and n>0]
    # Historical opening variety at the master preset; lower presets follow
    # their own conditioned policy instead of an expert opening book.
    if recorded and game["strength"] == "master" and board.fullmove_number <= 10:
        move = random.choices([m for m,n in recorded],weights=[n for m,n in recorded])[0]
        source = "BOOK"
    else:
        strength = PRACTICE_STRENGTH[game["strength"]]
        local_cfg = {"elo":strength,"oppo_elo":strength,"temperature":0.85,"top_p":0.95}
        sampled, top, _ = model.choose(board,local_cfg,candidates=8)
        move = sampled
        if move not in board.legal_moves:
            raise HTTPException(503,"Practice model did not return a legal move")
        source = "TAL_MODEL"
    reply = {"san":board.san(move),"uci":move.uci(),"source":source}
    board.push(move)
    return reply

def practice_state(game_id,game,reply=None):
    board=game["board"]
    done=board.is_game_over(claim_draw=True) or len(board.move_stack)>=300
    return {"game_id":game_id,"fen":board.fen(),"moves":[m.uci() for m in board.move_stack],
            "tal_move":reply,"strength":game["strength"],"conditioning_elo":PRACTICE_STRENGTH[game["strength"]],
            "human_side":"white" if game["human"] else "black","done":done,
            "result":board.result(claim_draw=True) if board.is_game_over(claim_draw=True) else ("1/2-1/2" if done else "*")}

@app.post("/practice/new")
def practice_new(request: PracticeStart):
    with practice_lock:
        now=time.monotonic()
        for gid in list(practice_games):
            if now-practice_games[gid]["updated"]>PRACTICE_TTL:
                del practice_games[gid]
        if len(practice_games)>=PRACTICE_MAX:
            raise HTTPException(503,"Practice capacity reached")
        gid=secrets.token_urlsafe(24)
        game={"board":chess.Board(),"human":request.side=="white","strength":request.strength,"updated":now}
        reply=practice_reply(game) if not game["human"] else None
        practice_games[gid]=game
        return practice_state(gid,game,reply)

@app.post("/practice/move")
def practice_move(request: PracticeMove):
    with practice_lock:
        game=practice_games.get(request.game_id)
        if game is None or time.monotonic()-game["updated"]>PRACTICE_TTL:
            practice_games.pop(request.game_id,None)
            raise HTTPException(404,"Practice game expired or not found")
        b=game["board"]
        if b.is_game_over(claim_draw=True) or len(b.move_stack)>=300 or b.turn!=game["human"]:
            raise HTTPException(409,"Practice game ended or wrong turn")
        try:
            b.push_uci(request.move)
        except ValueError as exc:
            raise HTTPException(400,"Illegal practice move") from exc
        try:
            reply=practice_reply(game)
        except Exception:
            b.pop()
            raise
        game["updated"]=time.monotonic()
        return practice_state(request.game_id,game,reply)
