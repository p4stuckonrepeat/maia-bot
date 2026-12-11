# language: Python 3.11, FastAPI
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional
import chess, time
from engine import Engine

app = FastAPI()

class MoveRequest(BaseModel):
    fen: Optional[str] = None
    board: Optional[list] = None
    side: Optional[str] = None
    castle: Optional[str] = None
    depth: int = 7
    max_seconds: float = 2.0

class MoveResponse(BaseModel):
    uci: str
    san: str
    eval_cp: int
    depth: int
    nodes: int
    ms: int

def _board_from_array(arr, side, castle):
    b = chess.Board(None)
    for idx, piece in enumerate(arr):
        if not piece: continue
        file = idx % 8
        py_rank = 7 - (idx // 8)
        sq = py_rank * 8 + file
        color = chess.WHITE if piece['c'] == 'w' else chess.BLACK
        sym = piece['p'].upper() if color == chess.WHITE else piece['p'].lower()
        b.set_piece_at(sq, chess.Piece.from_symbol(sym), color)
    b.turn = chess.WHITE if side == 'w' else chess.BLACK
    b.set_castling_fen([castle or ''])
    return b

@app.get("/health")
def health():
    return {"status": "ok", "engine": "hiraku-v20"}

@app.post("/move", response_model=MoveResponse)
def move(req: MoveRequest):
    try:
        board = chess.Board(req.fen) if req.fen else _board_from_array(req.board, req.side, req.castle)
    except Exception as e:
        raise HTTPException(400, f"bad board: {e}")
    if board.is_game_over():
        raise HTTPException(400, "game over")
    t0 = time.monotonic()
    eng = Engine(max_depth=req.depth, max_seconds=req.max_seconds)
    result = eng.best_move(board)
    if not result:
        raise HTTPException(500, "no move")
    m, score = result
    san = board.san(m)
    return MoveResponse(
        uci=m.uci(), san=san, eval_cp=score,
        depth=req.depth, nodes=eng.nodes,
        ms=int((time.monotonic() - t0) * 1000),
    )
