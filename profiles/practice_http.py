"""Bounded request and authentication shared by the ChessDS practice routes."""
import os
import secrets
from typing import Annotated, Literal
from uuid import UUID

import chess
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .history import HISTORY_PLIES, replay_position, reconstruct

BULLET_HISTORY_PLIES = 600
TARGETS = {"tal": 2720, "hiraku": 3200}


class HistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    root_fen: str = Field(max_length=128)
    moves: list[Annotated[str, Field(pattern=r"^[a-h][1-8][a-h][1-8][qrbn]?$")]] = Field(
        max_length=BULLET_HISTORY_PLIES
    )


OpeningMove = Annotated[str, Field(pattern=r"^[a-h][1-8][a-h][1-8]$")]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fen: str = Field(max_length=128)
    personality: Literal["tal", "hiraku"]
    target_elo: Literal[1600, 1800, 2000, 2200, 2400, 2600, 2720, 3200]
    pipeline_version: Literal["multipv_reweight", "maia_sample_vet"] = "multipv_reweight"
    style_version: Literal["tuned-v1"] = "tuned-v1"
    mode: Literal["raw", "signature"] = "raw"
    seed: int | None = None
    initial_clock_ms: int | None = Field(default=None, gt=0)
    clock_ms: int | None = Field(default=None, ge=0)
    opponent_clock_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    side: Literal["w", "b"] | None = None
    account_rating: int | None = Field(default=None, ge=0)
    strength_mode: Literal["custom", "clamped"] | None = None
    session_id: UUID | None = None
    previous_game_result: Literal["win", "loss", "draw"] | None = None
    session_game_number: int | None = Field(default=None, ge=0)
    history: HistoryRequest | None = None
    # Instant Play Bots clients can send the actual prior positions instead
    # of inferring UCI moves during animations. Empty means a fresh board.
    observed_positions: list[Annotated[str, Field(max_length=128)]] | None = Field(
        default=None, max_length=BULLET_HISTORY_PLIES)
    instant_book: bool = False
    # Explicit opt-in from the packaged Chromium Play Bots client.
    extension_policy: Literal["chrome-ideas-1"] | None = None
    plan_ahead: bool = False
    speculative_endgames: bool = False
    # Extra clock for previews only. Live Tal/Rapid model inputs stay unchanged.
    preview_clock_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    # Current position or projected positions indexed by opponent move.
    opening_recent: dict[Literal["now"] | OpeningMove, OpeningMove] = Field(default_factory=dict, max_length=64)
    time_control: Literal["bullet", "rapid"] | None = None


class PremoveRequest(Request):
    plan_version: Literal[3, 4, 5] = 3
    plan_mode: Literal["auto", "queue", "line"] = "auto"
    plan_moves: list[Annotated[str, Field(pattern=r"^[a-h][1-8][a-h][1-8][qrbn]?$")]] = Field(default_factory=list, max_length=12)
    past_openings: dict[Annotated[str, Field(max_length=100)], OpeningMove] = Field(default_factory=dict, max_length=128)
    plan_depth: Literal[1, 2, 3] = 1


def move_key(supplied):
    configured = os.getenv("MOVE_KEY", "")
    if not configured:
        raise HTTPException(503, "Move access is not configured")
    if not secrets.compare_digest(configured.encode(), (supplied or "").encode()):
        raise HTTPException(401, "Invalid X-Move-Key")


def position(req, *, bullet_history=False):
    try:
        board = chess.Board(req.fen)
    except ValueError as exc:
        raise HTTPException(422, "Malformed FEN") from exc
    if not board.is_valid():
        raise HTTPException(422, "Invalid board position")
    if board.is_game_over():
        raise HTTPException(422, "Game over")
    if req.history is not None:
        if len(req.history.moves) > HISTORY_PLIES and not bullet_history:
            raise HTTPException(422, "At most seven prior plies are supported")
        # A supplied history must identify both endpoints, including rights and counters.
        if len(req.fen.split()) != 6 or len(req.history.root_fen.split()) != 6:
            raise HTTPException(422, "History requires complete FENs")
        try:
            replayed = replay_position(req.history.root_fen, req.history.moves)
        except ValueError as exc:
            raise HTTPException(422, "Invalid position history") from exc
        if replayed.fen() != board.fen():
            raise HTTPException(422, "History does not reach the requested FEN")
        if replayed.is_game_over():
            raise HTTPException(422, "Game over")
        board = replayed
    return board

def extension_position(req):
    """The observed trail is optional context, never a substitute for the board."""
    if req.observed_positions is not None:
        if not req.instant_book or req.side is None or req.history is not None:
            raise HTTPException(422, "Expected a single history format for Play Bots")
        current = position(req, bullet_history=True)
        try:
            board = reconstruct(req.observed_positions, current, BULLET_HISTORY_PLIES)
        except ValueError as exc:
            raise HTTPException(422, "Invalid reconstructed history") from exc
        if board.is_game_over():
            raise HTTPException(422, "Game over")
        return board, bool(req.observed_positions and not board.move_stack)
    try:
        return position(req, bullet_history=True), False
    except HTTPException as error:
        # Only instant Play Bots presets may recover from a stale browser
        # trail. Never loosen FEN, terminal position, schema or auth checks.
        if (not req.instant_book or req.side is None or not req.history or
                error.detail not in ("Invalid position history",
                                     "History does not reach the requested FEN",
                                     "History requires complete FENs")):
            raise
        board = position(req.model_copy(update={"history": None}), bullet_history=True)
        return board, True
