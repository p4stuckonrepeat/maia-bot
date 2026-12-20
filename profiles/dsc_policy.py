"""Single-forward ChessDS policy for standard-chess computer practice.

DSC-23M predicts human moves in general; it is not a Tal or Hikaru checkpoint.
Only the separate practice selector can add a player-specific preference.
"""

from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass
from numbers import Real
from pathlib import Path

import chess

from .history import HISTORY_PLIES


MODEL_ID = "dsc-23m"
ARTIFACT_ID = "dsc-23m-v1"
WEIGHTS_SHA256 = "740d9393d041508b872643b0393569fdbb1662bb8a19e24159d980343d9f3189"
CONFIG_SHA256 = "26d70ab23179cc3ec5f46d6511166015287161c7802d0ad686ab67678ac73328"
TIME_CONTROLS = ("classical", "rapid", "blitz", "bullet")
RATING_SYSTEMS = ("fide", "lichess", "other")
VENUES = ("otb", "online")
REFERENCE_ELO = 2578


@dataclass(frozen=True)
class DSCPrediction:
    log_priors: dict[str, float]
    history_plies: int
    time_control: str
    model_id: str


def _check_artifact(path: Path, expected_digest: str) -> None:
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != expected_digest:
            raise RuntimeError(f"Checksum mismatch for {path.name}")


class DSCPolicy:
    """Use exactly the pinned history checkpoint, loaded locally onto CPU."""

    def __init__(self, model_dir: str | Path | None = None, *, model=None):
        if model is None:
            directory = Path(model_dir if model_dir is not None else os.getenv("DSC_MODEL_DIR", "/models"))
            weights = directory / f"{ARTIFACT_ID}.safetensors"
            _check_artifact(weights, WEIGHTS_SHA256)
            _check_artifact(weights.with_suffix(".json"), CONFIG_SHA256)
            from chessds_dsc import DSC

            # Explicit paths never download a model, even if the package cache is empty.
            model = DSC.load(MODEL_ID, checkpoint_path=weights, device="cpu", local_files_only=True)
        if model.model_id != ARTIFACT_ID or model.uses_history is not True:
            raise RuntimeError("Expected the published history-enabled ChessDS DSC-23M v1")
        self._model = model

    def predict(
        self,
        board: chess.Board,
        *,
        time_control: str,
        mover_elo: float = REFERENCE_ELO,
        opponent_elo: float = REFERENCE_ELO,
        rating_system: str = "other",
        venue: str = "online",
    ) -> DSCPrediction:
        if not isinstance(board, chess.Board) or board.chess960 or board.uci_variant != "chess":
            raise ValueError("Standard chess only")
        if not board.is_valid() or board.is_game_over():
            raise ValueError("Expected a valid, unfinished chess position")
        if time_control not in TIME_CONTROLS:
            raise ValueError("An explicit supported time control is required")
        if rating_system not in RATING_SYSTEMS or venue not in VENUES:
            raise ValueError("Unsupported rating system or venue")
        for elo in (mover_elo, opponent_elo):
            if isinstance(elo, bool) or not isinstance(elo, Real) or not math.isfinite(elo) or elo < 0:
                raise ValueError("Ratings must be finite non-negative numbers")

        # DSC's API expects absolute colors and handles side-to-move mirroring itself.
        white_elo, black_elo = (mover_elo, opponent_elo) if board.turn else (opponent_elo, mover_elo)
        expected = min(len(board.move_stack), HISTORY_PLIES)
        result = self._model.predict(
            board, white_elo=float(white_elo), black_elo=float(black_elo),
            time_control=time_control, rating_system=rating_system, venue=venue,
            use_history=None,
        )
        resolved = result.inputs
        if (resolved.fen, resolved.history_boards, resolved.time_control, resolved.rating_system,
                resolved.venue, resolved.elo_mover, resolved.elo_opponent) != (
                board.fen(), expected, time_control, rating_system, venue, mover_elo, opponent_elo):
            raise RuntimeError("ChessDS resolved different inputs than requested")
        probabilities = result.moves
        if probabilities.keys() != {move.uci() for move in board.legal_moves}:
            raise RuntimeError("ChessDS legal move mapping does not match the chess position")
        if (any(not math.isfinite(p) or not 0 < p <= 1 for p in probabilities.values())
                or not math.isclose(math.fsum(probabilities.values()), 1, rel_tol=1e-5, abs_tol=1e-8)):
            raise RuntimeError("ChessDS returned invalid legal move probabilities")
        # Do not rerank here, query child positions or reinterpret the auxiliary WDL head.
        return DSCPrediction({uci: math.log(p) for uci, p in probabilities.items()},
                             expected, time_control, MODEL_ID)
