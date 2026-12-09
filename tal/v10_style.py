"""Small, bounded historical-choice residual; no engine evaluations or future moves."""
from __future__ import annotations

import json
import math
from pathlib import Path

import chess

VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3.2,
          chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
BASE_FEATURES = ("check", "capture", "promotion", "quiet", "pressure_gain",
                 "defense_relief", "king_ring_coverage", "material_offer",
                 "development", "centralization", "rook_activity", "king_shield",
                 "support_previous_piece", "reverse_previous_move")
FEATURES = tuple(f"{phase}:{name}" for phase in ("opening", "middle", "ending")
                 for name in BASE_FEATURES)


def phase(board):
    nonpawn = sum(VALUES[t] * len(board.pieces(t, c))
                  for c in chess.COLORS for t in (2, 3, 4, 5))
    if nonpawn <= 26:
        return "ending"
    return "opening" if board.fullmove_number <= 12 else "middle"


def king_pressure(board, color):
    king = board.king(not color)
    if king is None:
        return 0, 0
    ring = chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]
    counts = [board.attackers_mask(color, s).bit_count() for s in chess.scan_forward(ring)]
    return sum(counts), sum(n > 0 for n in counts)


def shield(board, color):
    king = board.king(color)
    if king is None:
        return 0
    return sum(chess.square_distance(p, king) == 1 for p in board.pieces(chess.PAWN, color))


def features(board, move):
    """All inputs are available before the decision. Never mutate the caller."""
    if move not in board.legal_moves:
        raise ValueError("features require a legal move")
    side, piece = board.turn, board.piece_type_at(move.from_square)
    capture, check = board.is_capture(move), board.gives_check(move)
    before, coverage = king_pressure(board, side)
    danger, _ = king_pressure(board, not side)
    previous = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    child = board.copy(stack=False)
    child.push(move)
    after, after_coverage = king_pressure(child, side)
    after_danger, _ = king_pressure(child, not side)
    victim = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
    offer = 0.0
    # Exposure is a feature to learn, never an unconditional sacrifice reward.
    if any(m.to_square == move.to_square for m in child.generate_legal_captures()):
        offer = max(0, VALUES[piece] - VALUES.get(victim, 0)) / 9
    backrank = 0 if side else 7
    rank = chess.square_rank(move.to_square) if side else 7 - chess.square_rank(move.to_square)
    active_rook = piece == chess.ROOK and (
        rank == 6 or not any(chess.square_file(p) == chess.square_file(move.to_square)
                             for p in child.pieces(chess.PAWN, side)))
    previous_piece = child.piece_at(previous.to_square) if previous else None
    support = bool(previous_piece and previous_piece.color == side and
                   previous.to_square in child.attacks(move.to_square))
    base = [float(check), VALUES.get(victim, 0) / 9, float(bool(move.promotion)),
            float(not capture and not check), (after-before)/8,
            (danger-after_danger)/8, (after_coverage-coverage)/8, offer,
            float(piece in (chess.KNIGHT, chess.BISHOP) and
                  chess.square_rank(move.from_square) == backrank and board.fullmove_number <= 12),
            float(move.to_square in chess.SquareSet(chess.BB_CENTER)),
            float(active_rook), (shield(child, side)-shield(board, side))/3,
            float(support), float(bool(previous and move.from_square == previous.to_square
                                      and move.to_square == previous.from_square))]
    base = [max(-1., min(1., v)) for v in base]
    active = phase(board)
    return [v if active == ph else 0. for ph in ("opening", "middle", "ending") for v in base]


class HistoricalStyle:
    def __init__(self, path=None):
        path = Path(path or Path(__file__).with_name("v10_style.json"))
        data = json.loads(path.read_text())
        if data.get("features") != list(FEATURES):
            raise ValueError("historical style feature schema mismatch")
        self.weights = data["weights"]
        self.strength = float(data["strength"]) if data.get("enabled") else 0.
        if (len(self.weights) != len(FEATURES) or
            any(not math.isfinite(w) for w in self.weights) or
            not 0 <= self.strength <= 1):
            raise ValueError("invalid historical style artifact")
        self.artifact = data

    def apply(self, board, probabilities):
        if not self.strength:
            return dict(probabilities)
        adjusted = {}
        for uci, p in probabilities.items():
            row = features(board, chess.Move.from_uci(uci))
            delta = self.strength * sum(w*x for w, x in zip(self.weights, row, strict=True))
            adjusted[uci] = p * math.exp(max(-.35, min(.35, delta)))
        total = sum(adjusted.values())
        if not math.isfinite(total) or total <= 0:
            raise ValueError("invalid styled policy mass")
        return {u: p/total for u, p in adjusted.items()}
