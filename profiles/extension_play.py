"""Lightweight preferences and immediate finishes for the Play Bots presets."""
import math

import chess

from .toby_style import START_PLY

VERSION = "continuation-1"
FEATURES = {
    "tal": ("pawn_break", "king_pressure", "backward_quiet", "new_threat", "second_target"),
    "hikaru": ("opened_route", "prepared_square", "reinforced_target", "same_piece_again",
               "quiet_reversal", "advanced_pawn", "king_approach"),
}
# Rounded conditional-logit coefficients. See players.fit_extension_play.
COEFFICIENTS = {
    "tal": (.04871, .02476, -.06268, .08982, -.03693),
    "hikaru": (.05250, .12262, .05808, .08821, -.02729, .09174, .02388),
}


def recent(board):
    """Keep earlier preparations only while the preparing piece is still there."""
    past = board.copy(stack=6)
    plans = []
    for age, weight in enumerate((1., .6, .35)):
        if len(past.move_stack) < 2:
            break
        past.pop()
        move = past.pop()
        a, t = move.from_square, move.to_square
        if move.promotion or board.piece_at(t) != past.piece_at(a):
            continue
        if any(m.from_square == t or m.to_square == t for m in board.move_stack[-(2*age+1):]):
            continue
        opened = 0 if board.piece_at(a) else chess.BB_SQUARES[a]
        added = board.attacks_mask(t) & ~past.attacks_mask(a)
        plans.append((weight, t, opened, added))
    return plans


def features(name, board, moves):
    """One row per legal choice. Checks and attacked pieces can retreat freely."""
    us = board.turn
    enemy = not us
    plans = recent(board) if name == "hikaru" else ()
    prior = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    targets = board.occupied_co[enemy] & ~board.kings
    valuable = targets & ~board.pawns
    king = board.king(enemy)
    zone = chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]
    ending = board.occupied.bit_count() <= 12
    work = board.copy(stack=False)
    rows = []
    check = board.is_check()
    for m in moves:
        a, t = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        prev = board.attacks_mask(a)
        work.push(m)
        new = work.attacks_mask(t) & ~prev
        checks = work.is_check()
        work.pop()
        quiet = not (board.is_capture(m) or checks or m.promotion or check)
        unforced = quiet and not board.is_attacked_by(enemy, a)
        advance = (t//8 - a//8) * (1 if us else -1)
        if name == "tal":
            rows.append((
                bool(quiet and piece == chess.PAWN and new & board.pawns & targets),
                bool(new & zone and not ending), unforced and advance < 0,
                bool(new & valuable), (new & valuable).bit_count() >= 2,
            ))
            continue
        path = chess.between(a, t) | chess.BB_SQUARES[t]
        opened = support = pressure = again = 0.
        for discount, square, cleared, attacks in plans:
            if cleared & path:
                opened = max(opened, discount)
            if square == a:
                again = max(again, discount)
                continue
            if attacks & chess.BB_SQUARES[t]:
                support = max(support, discount)
            if attacks & new & targets:
                pressure = max(pressure, discount)
        rows.append((
            opened, support, pressure, again,
            bool(unforced and prior and a == prior.to_square and t == prior.from_square),
            piece == chess.PAWN and advance > 0 and (t//8 if us else 7-t//8) >= 5,
            ending and piece == chess.KING and chess.square_distance(t, king) < chess.square_distance(a, king),
        ))
    return rows


def allows_mate(board):
    """Check legal checking replies, including discovered checks and promotions."""
    for counter in board.legal_moves:
        if board.gives_check(counter):
            board.push(counter)
            lost = board.is_checkmate()
            board.pop()
            if lost:
                return True
    return False


def finishes(board, moves, weights, clock):
    """Keep multiple mating choices and leave room for misses."""
    defender = not board.turn
    lone = board.occupied_co[defender].bit_count() == 1
    work = board.copy(stack=12 if lone else False)
    total = sum(weights)
    mates, risks, safe = [], [], []
    # Bound reply checks on crowded boards. Do not penalize a desperate defense
    # unless another plausible move actually survives the same test.
    candidates = sorted((i for i, w in enumerate(weights) if w >= .015 * total),
                        key=lambda i: (-weights[i], moves[i].uci()))[:7]
    result = list(weights)
    for i, move in enumerate(moves):
        if not weights[i]:
            continue
        work.push(move)
        if work.is_checkmate():
            mates.append(i)
        elif lone:
            if work.is_stalemate() or work.is_insufficient_material():
                risks.append(i)
            elif work.occupied.bit_count() == 3 and any(work.is_capture(m) for m in work.legal_moves):
                risks.append(i)
            else:
                safe.append(i)
                if move.promotion == chess.QUEEN and not work.is_attacked_by(defender, move.to_square):
                    result[i] *= 3.
                elif work.is_repetition(2) and (work.queens or work.rooks):
                    result[i] *= .18
        elif i in candidates:
            (risks if allows_mate(work) else safe).append(i)
        work.pop()
    if sum(weights[i] for i in safe + mates) >= .08 * total:
        for i in risks:
            result[i] *= .06
    for i in mates:
        result[i] *= 8. if clock is not None and clock <= 5 else 14.
    return result


def adjust(name, board, moves, weights, clock):
    if len(moves) <= 1:
        return weights
    if board.ply() >= START_PLY:
        coef = COEFFICIENTS[name]
        weights = [w * math.exp(max(-.45, min(.45, sum(c*f for c, f in zip(coef, row)))))
                   for w, row in zip(weights, features(name, board, moves))]
    return finishes(board, moves, weights, clock)
