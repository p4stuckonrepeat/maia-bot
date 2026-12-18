"""Small Hikaru-specific policy tilt; position quality is gated separately."""
import chess

_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
          chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 99}
_CENTERS = chess.D4, chess.E4, chess.D5, chess.E5


def _king_danger(board, side):
    ring = chess.BB_KING_ATTACKS[board.king(side)]
    return sum(bool(board.attackers_mask(not side, sq)) for sq in chess.scan_forward(ring)) / ring.bit_count()


def _exposed(board, side):
    loss = 0
    for sq in chess.scan_forward(board.occupied_co[side] & ~board.kings):
        theirs = board.attackers_mask(not side, sq)
        if not theirs:
            continue
        value = _VALUE[board.piece_type_at(sq)]
        if not board.attackers_mask(side, sq):
            loss += value
        elif theirs & board.pawns and value > 1:
            loss += value - 1
    return loss


def _targets(board, from_sq, side):
    value = _VALUE[board.piece_type_at(from_sq)]
    valid = (board.attacks_mask(from_sq) & board.pin_mask(side, from_sq)
             & board.occupied_co[not side] & ~board.pawns & ~board.kings)
    return {sq for sq in chess.scan_forward(valid)
            if _VALUE[board.piece_type_at(sq)] > value or not board.attackers_mask(not side, sq)}


def hikaru_bonus(board, pv, cp):
    """Reward viable threats, practical defense and simple endgame conversion."""
    if not pv or not board.is_legal(pv[0]):
        return 0.0
    move, side = pv[0], board.turn
    child = board.copy(stack=False)
    child.push(move)
    at = move.to_square
    moved = child.piece_type_at(at)
    danger = _king_danger(board, side) - _king_danger(child, side)
    protected = _exposed(board, side) - _exposed(child, side)
    score = 0.42 * danger + 0.09 * max(-4, min(4, protected))
    new = _targets(child, at, side) - _targets(board, move.from_square, side)
    if new and moved != chess.KING:
        direct_check = bool(child.attacks_mask(at) & child.kings & child.occupied_co[not side])
        supported = bool(child.attackers_mask(side, at))
        value = _VALUE[moved]
        if not any(not supported or _VALUE[child.piece_type_at(reply.from_square)] < value
                   for reply in child.generate_legal_moves(to_mask=chess.BB_SQUARES[at])):
            score += 0.44 if len(new) >= 2 or direct_check else 0.15

    if not board.queens and (board.occupied & ~board.pawns & ~board.kings).bit_count() <= 4 and cp >= 50:
        if move.promotion == chess.QUEEN:
            score += 0.18
        elif moved == chess.KING:
            approach = (min(chess.square_distance(move.from_square, c) for c in _CENTERS)
                        - min(chess.square_distance(at, c) for c in _CENTERS))
            if approach > 0 and danger >= 0:
                score += 0.12
    return max(-0.65, min(0.75, score))
