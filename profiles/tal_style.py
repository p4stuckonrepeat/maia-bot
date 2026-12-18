"""Small Tal-specific policy tilt; position quality is gated separately."""
from itertools import islice

import chess


def _pressure(board, side):
    king = board.king(not side)
    if king is None:
        return 0, 0
    ring = chess.BB_KING_ATTACKS[king] & ~board.occupied_co[side]
    units = covered = twice = 0
    for square in chess.scan_forward(ring):
        attackers = board.attackers_mask(side, square) & ~board.kings
        # A pinned piece cannot contribute beyond its pin ray.
        for origin in chess.scan_forward(attackers):
            if not (board.pin_mask(side, origin) & chess.BB_SQUARES[square]):
                attackers &= ~chess.BB_SQUARES[origin]
        if attackers:
            covered += 1
            twice += attackers.bit_count() >= 2
            units |= attackers
    n = units.bit_count()
    return 2 * covered + min(3, twice) + 2 * min(2, max(0, n - 1)), n


def _material(board, side):
    return sum(value * (len(board.pieces(kind, side)) - len(board.pieces(kind, not side)))
               for kind, value in ((chess.PAWN, 1), (chess.KNIGHT, 3), (chess.BISHOP, 3),
                                   (chess.ROOK, 5), (chess.QUEEN, 9)))


def tal_bonus(board, pv, cp):
    """Reward coordinated, persistent initiative, not checks for their own sake."""
    if not pv or not -90 <= cp < 90000 or not board.is_legal(pv[0]):
        return 0.0
    side = board.turn
    base, _ = _pressure(board, side)
    line = board.copy(stack=False)
    line.push(pv[0])
    first, first_units = _pressure(line, side)
    gain = first - base
    if gain <= 0 or first_units < 2:
        return 0.0
    if len(pv) < 2 or not line.is_legal(pv[1]):
        return 0.0 if line.is_check() else min(0.24, 0.06 * gain)
    line.push(pv[1])
    answered, answered_units = _pressure(line, side)
    sustained = min(gain, answered - base)
    if sustained <= 0 or answered_units < 2:
        return 0.0
    danger_before, _ = _pressure(board, not side)
    danger_after, _ = _pressure(line, not side)
    bonus = min(0.85, 0.13 * sustained) - 0.08 * max(0, danger_after - danger_before)
    if len(pv) >= 3 and cp >= -75 and line.is_legal(pv[2]):
        original = _material(board, side)
        offered = original - _material(line, side)
        if offered >= 1:
            line.push(pv[2])
            follow, follow_units = _pressure(line, side)
            if original - _material(line, side) >= 1 and follow_units >= 2 and follow > base:
                bonus += min(0.50, 0.24 + 0.08 * offered)
    return min(1.35, max(0.0, bonus))


def _drops_heavy_piece_elsewhere(board, child, move):
    """Withhold a coached attack bonus on a clear off-square major-piece drop."""
    side = board.turn
    original = _material(board, side)
    targets = (child.rooks | child.queens) & child.occupied_co[side] & ~chess.BB_SQUARES[move.to_square]
    for reply in child.generate_legal_captures(to_mask=targets):
        child.push(reply)
        recoverable = original - _material(child, side) <= 3
        if not recoverable:
            for recover in child.generate_legal_captures(to_mask=chess.BB_SQUARES[reply.to_square]):
                child.push(recover)
                recoverable = original - _material(child, side) <= 3
                child.pop()
                if recoverable:
                    break
        child.pop()
        if not recoverable:
            return True
    return False


def tal_native_bonus(board, move):
    """Reward coordinated pressure that survives locally relevant legal replies."""
    if not board.is_legal(move):
        return 0.0
    side = board.turn
    base, _ = _pressure(board, side)
    child = board.copy(stack=False)
    child.push(move)
    first, units = _pressure(child, side)
    gain = first - base
    if gain <= 0 or units < 2 or _drops_heavy_piece_elsewhere(board, child, move):
        return 0.0
    checking = child.is_check()
    target = chess.BB_SQUARES[move.to_square]
    if child.ep_square is not None:
        target |= chess.BB_SQUARES[child.ep_square]
    replies = list(islice(child.generate_legal_moves() if checking else
                           child.generate_legal_captures(to_mask=target), 9))
    if len(replies) == 9 or (checking and not replies):
        return 0.0
    concession = 0
    if replies:
        original = _material(board, side)
        for reply in replies:
            takes_offer = bool(target & chess.BB_SQUARES[reply.to_square]) and child.is_capture(reply)
            child.push(reply)
            after, supporters = _pressure(child, side)
            gain = min(gain, after - base)
            if gain <= 0 or supporters < 2:
                return 0.0
            debt = original - _material(child, side) if takes_offer else 0
            if debt > 0:
                if debt > 3:
                    return 0.0
                # A trivially recovered piece is a trade, not a material offer.
                for recapture in child.generate_legal_captures(to_mask=chess.BB_SQUARES[reply.to_square]):
                    child.push(recapture)
                    recovered = _material(child, side) >= original
                    child.pop()
                    if recovered:
                        break
                else:
                    concession = max(concession, debt)
            child.pop()
    return min(0.85, 0.13 * gain) + (min(0.50, 0.24 + 0.08 * concession) if concession else 0.0)
