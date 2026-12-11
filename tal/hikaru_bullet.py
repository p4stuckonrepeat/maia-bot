"""Bounded Hikaru Bullet move preferences trained on public Bullet games."""
import json
import math
from pathlib import Path

import chess


def move_features(board, moves):
    rows = []
    legal_count = board.legal_moves.count()
    previous = board.peek() if board.move_stack else None
    for uci in moves:
        move = chess.Move.from_uci(uci)
        piece = board.piece_type_at(move.from_square)
        victim = board.piece_type_at(move.to_square) or 0
        rows.append([
            min(board.fullmove_number, 50) / 50, legal_count / 60,
            float(board.is_check()), float(board.gives_check(move)), float(board.is_capture(move)),
            victim / 6, float(bool(previous and previous.to_square == move.to_square)),
            float(board.is_castling(move)), float(move.to_square in chess.SquareSet(chess.BB_CENTER)),
            *(float(piece == n) for n in range(1, 7)),
        ])
    return rows


class HikaruBullet:
    def __init__(self):
        state = json.loads(Path(__file__).with_name("hikaru_bullet_style.json").read_text())["state"]
        self.hidden = state["0.weight"]
        self.bias = state["0.bias"]
        self.output = state["2.weight"][0]

    def apply(self, board, prior):
        peak = max(prior.values())
        if peak == 1.:
            return prior
        # The bounded residual cannot make candidates outside this range win.
        moves = [u for u, weight in prior.items() if weight >= peak * math.exp(-.5)]
        adjusted = dict(prior)
        for u, row in zip(moves, move_features(board, moves), strict=True):
            hidden = [math.tanh(b + sum(w*x for w, x in zip(weights, row, strict=True)))
                      for weights, b in zip(self.hidden, self.bias, strict=True)]
            adjusted[u] *= math.exp(.25 * math.tanh(sum(w*x for w, x in zip(self.output, hidden, strict=True))))
        total = sum(adjusted.values())
        return {u: p / total for u, p in adjusted.items()}
