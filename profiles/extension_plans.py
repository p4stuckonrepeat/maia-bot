"""Recognize concrete ideas among Toby's plausible moves, without an engine."""
import chess

from .tal_style import _pressure
from .toby_style import VALUES


def threats(board, side):
    """Enemy pieces under a cheaper or unanswered attack, including discovered ones."""
    targets = board.occupied_co[not side] & ~board.kings & ~board.pawns
    threatened = 0
    for target in chess.scan_forward(targets):
        value = VALUES[board.piece_type_at(target)]
        for source in chess.scan_forward(board.attackers_mask(side, target) & ~board.kings):
            if not board.pin_mask(side, source) & chess.BB_SQUARES[target]:
                continue
            if VALUES[board.piece_type_at(source)] < value or not board.is_attacked_by(not side, target):
                threatened |= chess.BB_SQUARES[target]
                break
    return threatened


def forcing_check(checked):
    """A check with at most two replies and no simple capture of the checker."""
    checkers = checked.checkers_mask()
    if not checkers:
        return False
    for i, reply in enumerate(checked.legal_moves):
        if i >= 2 or (chess.BB_SQUARES[reply.to_square] & checkers
                      and checked.is_capture(reply)) or checked.is_en_passant(reply):
            return False
    return True


def passed(board, side, square):
    """No enemy pawn ahead on this file or either neighboring file."""
    file, rank = chess.square_file(square), chess.square_rank(square)
    files = chess.BB_FILES[file]
    adjacent = files | chess.shift_left(files) | chess.shift_right(files)
    front = chess.BB_ALL << (8 * (rank + 1)) if side else (1 << (8 * rank)) - 1
    return not (board.pawns & board.occupied_co[not side] & adjacent & front)


def ideas(board, moves, pool, preparations, *, marginal=()):
    """Return one primary reason per reviewed move. Empty means no recognized cue."""
    us = board.turn
    enemy = not us
    before = threats(board, us)
    danger = threats(board, enemy)
    pressure = _pressure(board, us)[0]
    prior = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    work = board.copy(stack=10)
    result = {}
    for i in pool:
        m = moves[i]
        a, t = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        work.push(m)
        new = threats(work, us) & ~before
        attack, units = _pressure(work, us)
        advance = chess.square_rank(t) if us else 7-chess.square_rank(t)
        reverse = prior and a == prior.to_square and t == prior.from_square
        # A newly attacked piece can legitimately return to its old square.
        # Repeated checks may be the only escape, so leave those to Toby.
        if board.is_castling(m):
            reason = "castle"
        elif new and (work.is_check() or new.bit_count() >= 2):
            reason = "fork"
        elif work.is_check() and forcing_check(work):
            reason = "forcing check"
        elif danger and not board.is_capture(m) and not threats(work, enemy):
            reason = "defense"
        elif board.is_capture(m):
            reason = "capture"
        elif work.is_repetition(2):
            reason = "repeat"
        elif new:
            reason = "threat"
        elif units >= 2 and attack > pressure:
            reason = "king attack"
        elif work.is_check():
            reason = "check"
        elif (piece == chess.KNIGHT and advance >= 4
              and work.attackers_mask(us, t) & work.pawns
              and not work.attackers_mask(enemy, t) & work.pawns
              and work.attacks_mask(t) & work.occupied_co[enemy] & ~work.pawns
              and not work.is_pinned(us, t)):
            reason = "knight post"
        elif reverse and not board.is_attacked_by(enemy, a):
            reason = "reversal"
        elif piece == chess.PAWN and advance >= 4 and passed(work, us, t):
            reason = "passed pawn"
        elif piece == chess.PAWN and work.attacks_mask(t) & work.pawns & work.occupied_co[enemy]:
            reason = "pawn break"
        # A newly defended square can be incidental. For fringe moves require a
        # contested destination or a route our earlier move actually opened.
        elif any(square != a and (
                cleared & (chess.between(a, t) | chess.BB_SQUARES[t])
                or (attacks & chess.BB_SQUARES[t] and work.attacks_mask(square) & chess.BB_SQUARES[t]
                    and (i not in marginal or work.is_attacked_by(enemy, t))
                    and work.pin_mask(us, square) & chess.BB_SQUARES[t]))
                for _, square, cleared, attacks in preparations):
            reason = "prepared"
        elif (piece == chess.ROOK and chess.square_file(a) != chess.square_file(t)
              and not (work.pawns & work.occupied_co[us] & chess.BB_FILES[chess.square_file(t)])):
            reason = "rook file"
        elif (board.ply() < 32 and piece in (chess.BISHOP, chess.KNIGHT)
              and chess.square_rank(a) == (0 if us else 7) and advance > 0):
            reason = "development"
        else:
            reason = ""
        work.pop()
        result[i] = reason
    return result
