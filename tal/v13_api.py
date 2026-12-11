"""Tal v13 API: time-control profiles, causal-history analysis and sessions."""
from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
import io, os, secrets, threading, time, random
from pathlib import Path
from typing import Literal
import chess
import chess.pgn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from tal.v11_policy import PROFILES, immediate_choice
from tal.v13_policy import Tal13
from tal.v15_bullet import bullet_followups
from tal.practice_bullet import practice_choice

def load_practice(checkpoint, threads=2):
    from research.v6_independent.foundation_loader import load
    ref=load(checkpoint,"dsc-150m",threads=threads)
    # Pay first-forward initialization at startup, before readiness or game clocks.
    import torch
    from chessds_dsc.predictor import PositionInput
    import json
    from types import SimpleNamespace
    from tal.hikaru_bullet import HikaruBullet
    book = SimpleNamespace(data=json.loads(Path("book-hikaru.json").read_text()))
    policy = Tal13(ref, hikaru_book=book, hikaru_style=HikaruBullet())
    with torch.inference_mode():
        for size in (1,2):
            ref.net.predict_batch([PositionInput(chess.Board(),time_control='blitz') for _ in range(size)])
        bullet_sample = [PositionInput(chess.Board(), time_control="bullet")]
        started = time.monotonic()
        ref.net.predict_batch(bullet_sample)
        policy.policies["bullet"].last_call_seconds = time.monotonic() - started
    return policy

VERSION="16.0.1"
MODEL="ChessDS DSC-150M v1 / historical Tal book + bounded native reasoning + legal tactical proofs (unqualified candidate)"
TTL=7200
MAX_SESSIONS=16
MAX_PLIES=300
RATE_LIMIT=90
Mode = Literal["bullet", "blitz", "rapid", "classical"]

class Start(BaseModel):
    model_config=ConfigDict(extra="forbid")
    side:Literal["white","black"]="white"
    strength:Literal["advanced"]="advanced"
    mode:Mode="rapid"

class Move(BaseModel):
    model_config=ConfigDict(extra="forbid")
    game_id:str=Field(min_length=16,max_length=64)
    move:str=Field(min_length=4,max_length=5)

class SessionMove(BaseModel):
    model_config=ConfigDict(extra="forbid")
    move:str=Field(min_length=4,max_length=5)

class Review(BaseModel):
    model_config=ConfigDict(extra="forbid")
    pgn:str=Field(min_length=1,max_length=40000)
    max_positions:int=Field(default=4,ge=1,le=8)

class CompletedGame(Review):
    max_positions:int=Field(default=8,ge=1,le=8)

class LiveClock(BaseModel):
    model_config=ConfigDict(extra="forbid")
    remaining_ms:int=Field(ge=0,le=86400000)
    increment_ms:int=Field(ge=0,le=3600000)
    age_ms:int=Field(default=0,ge=0,le=60000)

class StudyPosition(BaseModel):
    model_config=ConfigDict(extra="forbid")
    fen:str=Field(default=chess.STARTING_FEN,min_length=1,max_length=160)
    moves:list[str]=Field(default_factory=list,max_length=400)
    mode:Mode="rapid"
    clock:LiveClock|None=None
    expected_fen:str|None=Field(default=None,min_length=1,max_length=160)
    repertoire_seed:str|None=Field(default=None,min_length=16,max_length=64,pattern=r"^[A-Za-z0-9_-]+$")

@dataclass
class Session:
    board:chess.Board=field(default_factory=chess.Board)
    human:bool=chess.WHITE
    mode:str="rapid"
    history:list=field(default_factory=list)
    updated:float=field(default_factory=time.monotonic)
    busy:bool=False

class CompletedBuilder(chess.pgn.GameBuilder):
    def begin_game(self):
        super().begin_game()
        self.marker=None
    def visit_result(self,result):
        self.marker=result
        super().visit_result(result)
    def result(self):
        return super().result(), self.marker

def completed_game(pgn):
    stream=io.StringIO(pgn)
    parsed=chess.pgn.read_game(stream,Visitor=CompletedBuilder)
    if parsed is None:raise ValueError("Provide one completed PGN")
    game,marker=parsed
    if game.errors or chess.pgn.read_game(stream) is not None:
        raise ValueError("Provide exactly one valid completed PGN")
    b=game.board()
    moves=list(game.mainline_moves())
    result=game.headers.get("Result","*")
    if type(b) is not chess.Board or b.fen()!=chess.STARTING_FEN or b.chess960 or not 1<=len(moves)<=400:
        raise ValueError("Only standard-start completed chess games are supported")
    if result not in {"1-0","0-1","1/2-1/2"} or marker!=result:
        raise ValueError("A consistent completed-game result is required")
    for m in moves:
        if b.is_game_over(claim_draw=False) or m not in b.legal_moves:
            raise ValueError("Invalid game history")
        b.push(m)
    end=b.outcome(claim_draw=False)
    if end is not None and end.result()!=result:
        raise ValueError("Result contradicts the terminal position")
    return moves,result

def create_app(policy,api_key,cors_origins=None):
    if not api_key or len(api_key)<16:
        raise RuntimeError("Set TAL_API_KEY (at least 16 characters)")
    app=FastAPI(title="MaiaBot v16",version=VERSION,
                description="Private standalone opponent and aggregate completed-game review",
                docs_url=None,redoc_url=None,openapi_url=None)
    # Browser access for approved origins; authentication and route contracts remain unchanged.
    if cors_origins is None:
        cors_origins=[origin.strip() for origin in os.environ.get(
            "TAL_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",") if origin.strip()]
    if "*" in cors_origins:
        raise RuntimeError("TAL_CORS_ORIGINS must contain explicit origins, not '*'")
    app.add_middleware(CORSMiddleware,allow_origins=cors_origins,
                       allow_methods=["GET","POST","OPTIONS"],
                       allow_headers=["Content-Type","Authorization","X-API-Key"],
                       allow_credentials=False,max_age=600)
    from tal.v13_cancel import DisconnectCancellation
    app.add_middleware(DisconnectCancellation)
    sessions={}
    state_lock=threading.RLock()
    infer_lock=threading.Lock()
    rates=deque()
    rate_lock=threading.Lock()

    def auth(x_api_key:str|None=Header(default=None,alias="X-API-Key"),
             authorization:str|None=Header(default=None)):
        token=(x_api_key or "").strip() or (authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else "")
        if not token or not secrets.compare_digest(token,api_key):
            raise HTTPException(401,"Invalid or missing API key")

    def limit():
        now=time.monotonic()
        with rate_lock:
            while rates and now-rates[0]>=60:rates.popleft()
            if len(rates)>=RATE_LIMIT:raise HTTPException(429,"Rate limit exceeded")
            rates.append(now)

    def purge():
        now=time.monotonic()
        for gid,s in list(sessions.items()):
            if not s.busy and now-s.updated>TTL:del sessions[gid]

    def snapshot(gid,s,reply=None):
        b=s.board
        end=b.outcome(claim_draw=True)
        return {"game_id":gid,"session_id":gid,"fen":b.fen(),
                "moves":[m.uci() for m in b.move_stack],"history":list(s.history),
                "tal_move":reply,"strength":"advanced","conditioning_elo":None,"human_side":"white" if s.human else "black","mode":s.mode,
                "done":end is not None or b.ply()>=MAX_PLIES,
                "result":end.result() if end is not None else ("1/2-1/2" if b.ply()>=MAX_PLIES else "*"),
                "api_version":VERSION,"style":"tal-book-adaptive"}

    def choose(b,seed=None,mode="rapid",clock=None,cancel=None):
        started=time.monotonic()
        quick,reason=immediate_choice(b)
        if quick is not None:
            details={"depth":1,"evaluated_boards":0,"fast_path":reason.lower(),
                     "mode":mode,"history_plies":len(b.move_stack),"cache_hit":False,
                     "elapsed_ms":round(1000*(time.monotonic()-started),1)}
            return chess.Move.from_uci(quick),reason,details,None
        default_book = getattr(policy, 'book', None)
        book = policy.opening_book(mode) if hasattr(policy, 'opening_book') else default_book
        book_data = getattr(book, 'data', None)
        if book_data is not None:
            from tal.v10_book import historical_choice
            book_move=historical_choice(book_data,b,seed,mode=mode)
            if book_move is not None:
                return chess.Move.from_uci(book_move),('BOOK_HIKARU_HISTORICAL' if book is not default_book else 'BOOK_TAL_HISTORICAL'),{
                    'depth':0,'evaluated_boards':0,'fast_path':'book','mode':mode,
                    'elapsed_ms':round(1000*(time.monotonic()-started),3)},None
        # A complete local mate proof needs no neural evaluation or inference lock.
        if mode != "bullet":
            from tal.v11_tactics import forced_mate_two, Budget, ProofBudget
            proof_seconds=.015
            if clock is not None:
                proof_seconds=min(proof_seconds,max(0.,(clock['remaining_ms']-clock.get('age_ms',0))/1000-.05))
            budget=Budget(384,proof_seconds)
            try:
                proof=forced_mate_two(b,budget) if proof_seconds>0 else None
            except ProofBudget:
                proof=None
            if proof is not None:
                elapsed=round(1000*(time.monotonic()-started),3)
                return chess.Move.from_uci(proof['first']),'TAL13_PROVEN_MATE_FAST',{
                    'depth':proof['attacking_moves']*2-1,'evaluated_boards':0,
                    'inference_calls':0,'fast_path':'proved_mate','proof':proof,
                    'proof_nodes':budget.visited,'server_total_ms':elapsed,
                    'elapsed_ms':elapsed,'mode':mode},None
        from tal.v10_policy import history_key
        cached=getattr(policy,'cache',{}).get((mode,history_key(b),seed))
        if cached is not None:
            u,source,stats,probability=cached
            m=b.parse_uci(u)
            if m in b.legal_moves:
                return m,source,{**stats,'cache_hit':True,'server_total_ms':round(1000*(time.monotonic()-started),3)},probability
        wait_seconds=2.
        if clock is not None:
            from tal.v11_clock import allocate
            allocation=allocate(b,clock)
            wait_seconds=min(wait_seconds,allocation['budget_seconds'])
        lock_started=time.monotonic()
        acquired=False
        end=lock_started+max(0.,wait_seconds)
        while not acquired:
            if cancel is not None and cancel.is_set():raise HTTPException(499,'Request abandoned')
            acquired=infer_lock.acquire(timeout=min(.025,max(0.,end-time.monotonic())))
            if not acquired and time.monotonic()>=end:raise HTTPException(503,'Inference busy; retry the current position')
        lock_ms=1000*(time.monotonic()-lock_started)
        policy_started=time.monotonic()
        for search in getattr(policy,'policies',{}).values():search.cancel_check=cancel.is_set if cancel is not None else None
        try:
            if clock is not None and hasattr(policy,'select_clocked'):
                current={**clock,'age_ms':clock.get('age_ms',0)+int((time.monotonic()-started)*1000)}
                u=policy.select_clocked(b,mode,seed,current)
            else:
                u=policy.select(b,mode,seed) if hasattr(policy,'select') else policy(b)
            if cancel is not None and cancel.is_set():raise HTTPException(499,'Request abandoned')
            m=b.parse_uci(u)
            if m not in b.legal_moves:raise ValueError("illegal opponent move")
            details=dict(getattr(policy,"last_stats",{}))
            details.update(server_total_ms=round(1000*(time.monotonic()-started),3),
                           lock_wait_ms=round(lock_ms,3),
                           policy_ms=round(1000*(time.monotonic()-policy_started),3))
            return m,getattr(policy,"last_source","TAL11"),details,getattr(policy,"last_policy",None)
        except HTTPException:raise
        except Exception as exc:
            if cancel is not None and cancel.is_set():raise HTTPException(499,'Request abandoned') from exc
            raise HTTPException(503,"Experimental opponent could not complete its turn") from exc
        finally:
            for search in getattr(policy,'policies',{}).values():search.cancel_check=None
            infer_lock.release()

    def reply(b,human,history,seed,mode="rapid"):
        if b.is_game_over(claim_draw=True) or b.ply()>=MAX_PLIES:return None
        if b.turn==human:raise HTTPException(409,"Not the opponent's turn")
        m,source,details,probability=choose(b,seed,mode)
        if mode == "bullet":
            sampled, session_probability = practice_choice(b, m, details, seed)
            if session_probability is not None:
                details = {**details, "practice_variety": True}
                if sampled != m:
                    details.pop("continuations", None)
                m, probability, source = sampled, session_probability, "HIKARU16_PRACTICE"
        row={"san":b.san(m),"uci":m.uci(),"source":source,"policy":probability,"by":"tal","search":details}
        b.push(m);history.append(row)
        return row

    @app.get("/")
    @app.get("/health")
    def health():
        with state_lock:
            purge()
            count=len(sessions)
        return {"ok":True,"api_version":VERSION,"architecture":"stateful-session",
                "model":MODEL,"auth":True,"active_sessions":count,"session_ttl_s":TTL,
                "practice":"POST /practice/new and /practice/move",
                "completed_review":"POST /review or GET/POST /analyze with completed PGN",
                "study":"POST /study (position prediction)",
                "analysis":"GET /analyze?fen=...; POST /analyze (fen or completed PGN)",
                "position_study":"GET /analyze with FEN (authenticated position prediction)",
                "reasoning_plies":2,"maximum_reasoning_plies":6,"opening_book":"historical Tal, first 12 moves","qualification":"experimental",
                "fixed_strength":True,"external_game_analysis":True,
                "default_mode":"rapid",
                "modes":{name:{"max_depth":p.max_depth,"max_boards":p.max_boards,
                               "soft_budget_ms":int(1000*p.soft_seconds)} for name,p in PROFILES.items()},
                "history_input":"POST /analyze: fen (initial), moves (UCI), expected_fen (current)",
                "clock_input":{"field":"clock","units":"milliseconds","source":"client snapshot","required":["remaining_ms","increment_ms"]},
                "deadline_semantics":"checks between native batches; in-flight forwards are not preempted",
                "initiative_profile":"v16",
                "personalities":{"bullet":"Hikaru","blitz":"Tal","rapid":"Tal","classical":"Tal"},
                "style_adjustment_enabled":bool(getattr(getattr(policy,"style",None),"strength",0))}

    @app.get("/healthz")
    def live():return {"status":"ok"}

    @app.get("/readyz")
    def ready():return {"status":"ready","api_version":VERSION}

    @app.post("/practice/new",dependencies=[Depends(auth)])
    @app.post("/session",dependencies=[Depends(auth)])
    def new(req:Start):
        limit()
        s=Session(human=req.side=="white",mode=req.mode,busy=True)
        gid=secrets.token_urlsafe(24)
        with state_lock:
            purge()
            if len(sessions)>=MAX_SESSIONS:raise HTTPException(503,"Practice capacity reached")
            sessions[gid]=s
        try:
            r=reply(s.board,s.human,s.history,gid,s.mode) if not s.human else None
            with state_lock:
                s.busy=False;s.updated=time.monotonic()
                return snapshot(gid,s,r)
        except Exception:
            with state_lock:sessions.pop(gid,None)
            raise

    @app.post("/practice/move",dependencies=[Depends(auth)])
    def move(req:Move):
        limit()
        with state_lock:
            purge()
            s=sessions.get(req.game_id)
            if s is None:raise HTTPException(404,"Practice session expired or not found")
            if s.busy:raise HTTPException(409,"Session busy")
            if s.board.is_game_over(claim_draw=True) or s.board.ply()>=MAX_PLIES or s.board.turn!=s.human:
                raise HTTPException(409,"Practice game ended or wrong turn")
            b=s.board.copy(stack=True)
            hist=list(s.history)
            try:m=b.parse_uci(req.move)
            except ValueError as exc:raise HTTPException(400,"Illegal practice move") from exc
            if m not in b.legal_moves:raise HTTPException(400,"Illegal practice move")
            hist.append({"san":b.san(m),"uci":m.uci(),"source":"HUMAN","by":"human"})
            b.push(m)
            s.busy=True
        try:
            r=reply(b,s.human,hist,req.game_id,s.mode)
            with state_lock:
                s.board=b;s.history=hist;s.updated=time.monotonic()
                return snapshot(req.game_id,s,r)
        finally:
            with state_lock:s.busy=False;s.updated=time.monotonic()

    @app.post("/session/{session_id}/move",dependencies=[Depends(auth)])
    def session_move(session_id:str,req:SessionMove):
        if not 16<=len(session_id)<=64:raise HTTPException(404,"Session not found")
        return move(Move(game_id=session_id,move=req.move))

    @app.get("/session/{session_id}",dependencies=[Depends(auth)])
    def session_get(session_id:str):
        with state_lock:
            purge()
            s=sessions.get(session_id)
            if s is None:raise HTTPException(404,"Session not found or expired")
            if s.busy:raise HTTPException(409,"Session busy")
            s.updated=time.monotonic()
            return snapshot(session_id,s)

    @app.post("/review",dependencies=[Depends(auth)])
    def review(req:Review):
        limit()
        try:moves,result=completed_game(req.pgn)
        except (ValueError,TypeError) as exc:raise HTTPException(400,str(exc)) from exc
        b=chess.Board()
        count=min(len(moves),req.max_positions)
        indices={i*len(moves)//count for i in range(count)}
        matches=0;reviewed=0
        for i,m in enumerate(moves):
            if i in indices and not b.is_game_over(claim_draw=True):
                matches+=int(choose(b)[0]==m);reviewed+=1
            b.push(m)
        return {"result":result,"plies":len(moves),"positions_reviewed":reviewed,
                "review_policy":"deterministic_completed_game_aggregate",
                "matches":matches,"match_rate":matches/reviewed if reviewed else None,
                "api_version":VERSION}
    def analyze_position(fen, moves, mode="rapid", expected_fen=None, repertoire_seed=None, clock=None,cancel=None):
        limit()
        try:
            if len(fen.split())!=6:raise ValueError("Provide all six FEN fields")
            board=chess.Board(fen)
            if not board.is_valid():raise ValueError("Invalid standard chess position")
            for uci in moves:
                if board.is_game_over(claim_draw=False):
                    raise ValueError("Moves after terminal position")
                move=board.parse_uci(uci)
                if move not in board.legal_moves:raise ValueError("Illegal study move")
                board.push(move)
        except (ValueError,TypeError) as exc:
            raise HTTPException(400,"Invalid standard chess FEN or move history") from exc
        if expected_fen is not None:
            try:
                expected=chess.Board(expected_fen)
                if not expected.is_valid() or expected.fen()!=board.fen():
                    raise ValueError("history does not match expected FEN")
            except ValueError as exc:
                raise HTTPException(409,"Move history does not match the current board") from exc
        details={};probability=None
        if board.is_game_over(claim_draw=False):
            best,uci,source=None,None,"END"
        else:
            predicted,source,details,probability=choose(board,seed=repertoire_seed,mode=mode,clock=clock,cancel=cancel)
            best,uci=board.san(predicted),predicted.uci()
            if mode == "bullet":
                details = {**details, "bullet_followups": bullet_followups(board, predicted, details)}
        return {"ok":True,"mode":"position_analysis","fen":board.fen(),
                "best":best,"uci":uci,"source":source,"policy":probability,
                "time_control":mode,"search":details,"history_plies":len(board.move_stack),
                "draw_claim_available":board.can_claim_draw(),
                "side_to_move":"white" if board.turn else "black",
                "fullmove_number":board.fullmove_number,"halfmove_clock":board.halfmove_clock,
                "api_version":VERSION,"move_recommendations":uci is not None}

    @app.post("/study",dependencies=[Depends(auth)])
    def study(position:StudyPosition,response:Response,request:Request):
        response.headers["Cache-Control"]="no-store"
        return analyze_position(position.fen,position.moves,position.mode,position.expected_fen,position.repertoire_seed,position.clock.model_dump() if position.clock else None,request.scope.get("tal_cancel"))

    @app.post("/analyze",dependencies=[Depends(auth)])
    def analyze_post(body:CompletedGame|StudyPosition,response:Response,request:Request):
        response.headers["Cache-Control"]="no-store"
        if isinstance(body,StudyPosition):
            return study(body,response,request)
        return review(body)

    @app.get("/analyze",dependencies=[Depends(auth)])
    def analyze_get(response:Response,request:Request,pgn:str|None=Query(default=None,min_length=1,max_length=40000),
                    fen:str|None=Query(default=None,min_length=1,max_length=160),
                    max_positions:int=Query(default=4,ge=1,le=8),mode:Mode="rapid"):
        response.headers["Cache-Control"]="no-store"
        if (pgn is None)==(fen is None):
            raise HTTPException(422,"Provide exactly one of pgn or fen")
        if pgn is not None:
            return review(Review(pgn=pgn,max_positions=max_positions))
        return analyze_position(fen,[],mode,cancel=request.scope.get("tal_cancel"))
    return app

def build():
    key=os.environ.get("TAL_API_KEY") or os.environ.get("API_KEY") or ""
    if len(key)<16:raise RuntimeError("Configure TAL_API_KEY before starting")
    checkpoint=Path(os.environ.get("TAL_CHECKPOINT","dsc/dsc-150m-v1.safetensors"))
    return create_app(load_practice(checkpoint,threads=2),key)
