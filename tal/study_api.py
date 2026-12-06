"""Tal v2 hosted study API. No browser game integration."""
import json
import os
from pathlib import Path
import chess
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from bot.engine import Maia
from bot.book import key

checkpoint = Path(os.environ.get("TAL_CHECKPOINT", "candidate.pt"))
if not checkpoint.is_file():
    raise RuntimeError("Winning Tal v2 checkpoint missing")
model = Maia("maia3-79m", str(checkpoint))
book = json.loads(Path("book-tal.json").read_text())
cfg = {"elo":2600,"oppo_elo":2600,"temperature":0.6,"top_p":1.0}
app = FastAPI(title="Tal v2 study API", version="2.0")

class StudyPosition(BaseModel):
    fen: str = Field(default=chess.STARTING_FEN, max_length=150)
    moves: list[str] = Field(default_factory=list, max_length=300)

@app.get("/")
@app.get("/health")
def health():
    return {"ok":True,"model":"tal-v2-blocks-2","checkpoint_run":47687974117,
            "book":"book-tal.json","mode":"standalone study and permitted practice"}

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
