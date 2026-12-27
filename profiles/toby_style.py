"""Small player-specific policy heads. The Toby network is frozen."""
import json
from pathlib import Path

import chess
import numpy as np

VERSION = "toby-style-1"
VALUES = (0, 1, 3, 3, 5, 9, 0)
LIMIT = .85
START_PLY = 20


def load_heads():
    data = json.loads(Path(__file__).with_name('toby_style.json').read_text())
    if data['version'] != VERSION:
        raise ValueError('Unknown style weights')
    heads = {player: {k: np.asarray(v) for k, v in head.items()}
             for player, head in data['heads'].items()}
    if set(heads) != {'tal', 'hikaru'}:
        raise ValueError('Missing player style')
    for head in heads.values():
        if not all(np.isfinite(v).all() for v in head.values()):
            raise ValueError('Invalid style weights')
    return heads


def inputs(board, moves, policy, clock):
    """Move and context inputs, relative to the mover. Never mutate the caller."""
    us = board.turn
    enemy = not us
    king = board.king(enemy)
    end = max(0., min(1., (24-board.occupied.bit_count()) / 12))
    rush = 0. if clock is None else max(0., 1.-clock/20)
    last = board.peek() if board.move_stack else None
    own = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    targets = board.occupied_co[enemy] & ~board.pawns
    work = board.copy(stack=False)
    rows = []
    top = max(policy)
    for m, prob in zip(moves, policy):
        a, b = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        victim = board.piece_type_at(b) or (chess.PAWN if board.is_en_passant(m) else 0)
        advance = (chess.square_rank(b)-chess.square_rank(a)) * (1 if us else -1)
        file = chess.square_file(b)
        prev = board.attacks_mask(a)
        work.push(m)
        attacks = work.attacks_mask(b)
        new = attacks & ~prev
        check = work.is_check()
        defended = work.is_attacked_by(us, b)
        attacked = work.is_attacked_by(enemy, b)
        work.pop()
        gap = max(-5., np.log(max(prob, 1e-20)/top))
        pawn_push = piece == chess.PAWN and not victim
        rows.append([
            gap, prob, prob == top, gap*(top-.5), gap*end, gap*rush,
            *[piece == p for p in chess.PIECE_TYPES],
            victim != 0, VALUES[victim]/5, bool(victim and last and last.to_square == b),
            bool(victim and VALUES[victim] == VALUES[piece]), check, bool(m.promotion),
            advance/3, advance < 0, file in (3, 4), file in (0, 7),
            (chess.square_distance(a, king)-chess.square_distance(b, king))/3,
            chess.square_distance(b, king) <= 2, bool(new & chess.BB_KING_ATTACKS[king]),
            bool(new & targets), bool(new & (board.rooks | board.queens) & targets),
            bool(new & board.occupied_co[us] & ~board.pawns),
            attacked, attacked and not defended, defended,
            board.is_attacked_by(enemy, a) and not attacked,
            bool(own and own.to_square == a), bool(own and own.to_square == a and own.from_square == b),
            pawn_push,
            pawn_push and file in (0, 1, 6, 7),
            piece == chess.ROOK and not board.pawns & chess.BB_FILES[file],
            end*advance/3, end*check, end*bool(victim), rush*check, rush*bool(victim),
        ])
    return np.asarray(rows, dtype=float)


def features(board, moves, policy, clock):
    x = inputs(board, moves, policy, clock)
    return x - np.asarray(policy) @ x


def forward(x, head):
    hidden = np.tanh(x @ head['w'] + head['b'])
    adjustment = LIMIT * np.tanh((x @ head['skip'] + hidden @ head['out'])/LIMIT)
    return adjustment, hidden


def weights(board, moves, policy, clock, control, head):
    base = np.asarray(policy) ** (1 / (1.2 if control == 'bullet' else 1.))
    if board.ply() < START_PLY or len(moves) < 2:
        return base.tolist()
    x = features(board, moves, policy, clock)
    adjustment, _ = forward(x, head)
    return (base * np.exp(adjustment)).tolist()
