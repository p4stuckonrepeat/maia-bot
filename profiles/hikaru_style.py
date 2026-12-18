"""Small Hikaru-specific policy tilt; position quality is gated separately."""
import chess

_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
          chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 99}
_CENTERS = chess.D4, chess.E4, chess.D5, chess.E5


def _king_danger(board, side):
    ring = chess.BB_KING_ATTACKS[board.king(side)]
    return sum(bool(board.attackers_mask(not side, sq)) for sq in chess.scan_forward(ring)) / ring.bit_count()


def _exposed(board, side, *, legal_support=False):
    loss = 0
    for sq in chess.scan_forward(board.occupied_co[side] & ~board.kings):
        theirs = board.attackers_mask(not side, sq)
        if not theirs:
            continue
        value = _VALUE[board.piece_type_at(sq)]
        target = chess.BB_SQUARES[sq]
        defenders = board.attackers_mask(side, sq)
        supported = (any(board.pin_mask(side, piece) & target for piece in chess.scan_forward(defenders))
                     if legal_support else bool(defenders))
        if not supported:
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


def hikaru_bonus(board, pv, cp=None):
    """Reward viable threats, practical defense and simple endgame conversion."""
    if not pv or not board.is_legal(pv[0]):
        return 0.0
    move, side = pv[0], board.turn
    child = board.copy(stack=False)
    child.push(move)
    at = move.to_square
    moved = child.piece_type_at(at)
    danger = _king_danger(board, side) - _king_danger(child, side)
    protected = (_exposed(board, side, legal_support=cp is None)
                 - _exposed(child, side, legal_support=cp is None))
    score = 0.42 * danger + 0.09 * max(-4, min(4, protected))
    new = _targets(child, at, side) - _targets(board, move.from_square, side)
    if new and moved != chess.KING:
        direct_check = bool(child.attacks_mask(at) & child.kings & child.occupied_co[not side])
        supported = bool(child.attackers_mask(side, at))
        value = _VALUE[moved]
        if not any(not supported or _VALUE[child.piece_type_at(reply.from_square)] < value
                   for reply in child.generate_legal_moves(to_mask=chess.BB_SQUARES[at])):
            score += 0.44 if len(new) >= 2 or direct_check else 0.15

    if cp is None:
        score += _native_endgame(board, child, move, side, danger)
    elif not board.queens and (board.occupied & ~board.pawns & ~board.kings).bit_count() <= 4 and cp >= 50:
        if move.promotion == chess.QUEEN:
            score += 0.18
        elif moved == chess.KING:
            approach = (min(chess.square_distance(move.from_square, c) for c in _CENTERS)
                        - min(chess.square_distance(at, c) for c in _CENTERS))
            if approach > 0 and danger >= 0:
                score += 0.12
    return max(-0.65, min(0.75, score))


def _passers(board, side):
    own = board.pieces_mask(chess.PAWN, side)
    opposing = board.pieces_mask(chess.PAWN, not side)
    result = []
    for sq in chess.scan_forward(own):
        file, rank = chess.square_file(sq), chess.square_rank(sq)
        files = chess.BB_FILES[file]
        if file:
            files |= chess.BB_FILES[file - 1]
        if file < 7:
            files |= chess.BB_FILES[file + 1]
        ahead = ~((1 << (8 * (rank + 1))) - 1) if side else (1 << (8 * rank)) - 1
        if not opposing & files & ahead:
            result.append(sq)
    return result


def _native_endgame(board, child, move, side, danger):
    if board.queens or (board.occupied & ~board.pawns & ~board.kings).bit_count() > 4:
        return 0.0
    before, at = move.from_square, move.to_square
    piece = board.piece_type_at(before)
    if move.promotion in (chess.QUEEN, chess.ROOK):
        if not any(child.generate_legal_captures(to_mask=chess.BB_SQUARES[at])) and not child.is_stalemate():
            return 0.18 if move.promotion == chess.QUEEN else 0.10
        return 0.0
    if piece == chess.PAWN:
        rank = chess.square_rank(at if side else chess.square_mirror(at))
        return 0.20 if rank >= 4 and at in _passers(child, side) and child.attackers_mask(side, at) else 0.0
    if piece != chess.KING:
        return 0.0

    def progress(goals):
        return (min(chess.square_distance(before, sq) for sq in goals)
                - min(chess.square_distance(at, sq) for sq in goals))

    enemy = not side
    ranks = {sq: chess.square_rank(sq if enemy else chess.square_mirror(sq))
             for sq in _passers(board, enemy)}
    if ranks and (furthest := max(ranks.values())) >= 3:
        blockers = [sq + (8 if enemy else -8) for sq in ranks if ranks[sq] == furthest]
        if progress(blockers) > 0 and danger >= -0.26:
            return 0.27 if at in blockers else 0.19
        return 0.0
    if danger < 0:
        return 0.0
    own_passers = _passers(board, side)
    if own_passers:
        return 0.14 if progress(own_passers) > 0 else 0.0
    return 0.10 if progress(_CENTERS) > 0 else 0.0
