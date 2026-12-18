"""Maia-first ranking using exact immediate-mate rules, not an engine."""
from dataclasses import dataclass
from math import exp, isfinite
from random import Random
from typing import Callable, Literal, Mapping

import chess

MAX_ROOTS = 12
PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
Guard = Literal["none", "mate_in_one", "avoided_mate_next", "forced_mate_next"]


@dataclass(frozen=True)
class MaiaChoice:
    move: chess.Move
    guard: Guard
    safe_count: int
    checked_roots: int
    shortlist: tuple[chess.Move, ...]

    @property
    def pv(self):
        return (self.move,)

    @property
    def source(self):
        return "maia"

    @property
    def cp(self):
        return None

    @property
    def delta_cp(self):
        return None


def _mates_now(board, move):
    board.push(move)
    try:
        return board.is_checkmate()
    finally:
        board.pop()


def _allows_mate(board, root):
    board.push(root)
    try:
        if board.halfmove_clock >= 150 or board.is_fivefold_repetition():
            return False
        return any(_mates_now(board, reply) for reply in board.generate_legal_moves())
    finally:
        board.pop()


def _capture_gain(board, move):
    captured = (1 if board.is_en_passant(move)
                else PIECE_VALUE.get(board.piece_type_at(move.to_square), 0))
    return captured + (PIECE_VALUE[move.promotion] - 1 if move.promotion else 0)


def _hanging_loss(board, root):
    """Pawn-unit proxy limited to the moved piece and direct legal recaptures."""
    gain = _capture_gain(board, root)
    board.push(root)
    try:
        target = chess.BB_SQUARES[root.to_square]
        if board.ep_square is not None:
            target |= chess.BB_SQUARES[board.ep_square]
        worst = 0
        for reply in board.generate_legal_captures(to_mask=target):
            taken = _capture_gain(board, reply)
            board.push(reply)
            try:
                payback = max((_capture_gain(board, m) for m in board.generate_legal_captures(
                    to_mask=chess.BB_SQUARES[reply.to_square])), default=0)
            finally:
                board.pop()
            worst = max(worst, taken - payback - gain)
        return worst
    finally:
        board.pop()


def choose_maia(board: chess.Board, logp: Mapping[str, float], *,
                bonus: Callable[[chess.Board, chess.Move], float] | None = None,
                temperature: float = 1.0, rng: Random | None = None,
                shortlist_size: int = 6, material_weight: float = 0.0) -> MaiaChoice:
    """Rank Maia roots by prior and style after the immediate mate checks.

    Check our one-move mates across all legal roots. Check opponent mate in
    one on the shortlist; if it is entirely unsafe, expand in Maia order to
    find a legal defense. No claims about deeper tactics are implied.
    """
    if type(shortlist_size) is not int or not 1 <= shortlist_size <= MAX_ROOTS:
        raise ValueError(f"shortlist_size must be an integer in [1, {MAX_ROOTS}]")
    if not isfinite(temperature) or temperature <= 0:
        raise ValueError("temperature must be finite and positive")
    if not isfinite(material_weight) or not 0 <= material_weight <= 1:
        raise ValueError("material_weight must be finite and in [0, 1]")
    if board.chess960 or board.uci_variant != "chess" or not board.is_valid() or board.is_game_over():
        raise ValueError("expected a valid, unfinished standard chess position")
    ordered = []
    for move in board.legal_moves:
        uci = move.uci()
        prior = logp.get(uci)
        if prior is None or not isfinite(prior):
            raise ValueError("finite Maia priors required for every legal move")
        ordered.append((-prior, uci, move))
    ordered.sort(key=lambda row: (row[0], row[1]))
    roots = tuple(row[2] for row in ordered)
    initial = roots[:shortlist_size]
    scratch = board.copy()

    def select(moves, use_material=False):
        ranked = []
        for move in moves:
            value = logp[move.uci()] / temperature
            if bonus is not None:
                value += bonus(board.copy(stack=False), move)
            if use_material and material_weight:
                value -= material_weight * _hanging_loss(scratch, move)
            if not isfinite(value):
                raise ValueError("non-finite profile rank")
            ranked.append((value, move.uci(), move))
        ranked.sort(key=lambda row: (-row[0], row[1]))
        if rng is None or len(ranked) == 1:
            return ranked[0][2]
        peak = ranked[0][0]
        return rng.choices(ranked, weights=[exp(row[0] - peak) for row in ranked], k=1)[0][2]

    mates = [move for move in roots if _mates_now(scratch, move)]
    if mates:
        return MaiaChoice(select(mates), "mate_in_one", len(mates), 0, initial)

    checked = len(initial)
    safe = [move for move in initial if not _allows_mate(scratch, move)]
    if safe:
        guard = "avoided_mate_next" if len(safe) != checked else "none"
        return MaiaChoice(select(safe, use_material=True), guard, len(safe), checked, initial)
    for move in roots[shortlist_size:]:
        checked += 1
        if not _allows_mate(scratch, move):
            return MaiaChoice(move, "avoided_mate_next", 1, checked, initial)
    return MaiaChoice(select(initial), "forced_mate_next", 0, checked, initial)
