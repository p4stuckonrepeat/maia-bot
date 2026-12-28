"""One exact opponent move and one conditional reply for computer practice."""
from dataclasses import dataclass

import chess

from .toby_style import VALUES


@dataclass(frozen=True)
class Plan:
    trigger: str
    fen: str
    reply: str
    reason: str

    def match(self, board):
        if not board.move_stack or board.peek().uci() != self.trigger or board.fen() != self.fen:
            return None
        move = chess.Move.from_uci(self.reply)
        return move if board.is_legal(move) and not board.is_game_over(claim_draw=True) else None


def anticipate(board, clock):
    """Choose at most one plausible trigger, before consulting the network."""
    legal = list(board.legal_moves)
    if not legal or board.is_game_over(claim_draw=True):
        return None
    if len(legal) == 1:
        return legal[0], 'forced'
    if board.move_stack:
        square = board.peek().to_square
        captures = [m for m in legal if board.is_capture(m) and
                    (m.to_square == square or board.is_en_passant(m))]
        if captures:
            def priority(m):
                return (m.promotion != chess.QUEEN, VALUES[board.piece_type_at(m.from_square)], m.uci())
            return min(captures, key=priority), 'exchange'
    if clock is not None and clock <= 10 and board.occupied.bit_count() <= 10:
        # In a race, consider the opponent's furthest straight pawn push.
        pushes = [m for m in legal if board.piece_type_at(m.from_square) == chess.PAWN
                  and not board.is_capture(m) and m.promotion in (None, chess.QUEEN)]
        if pushes:
            def advance(m):
                rank = chess.square_rank(m.to_square)
                return rank if board.turn else 7-rank
            move = max(pushes, key=advance)
            if advance(move) >= 4:
                return move, 'race'
        # Lone king chasing the leading pawn. Require a clear approach to
        # its promotion square. Never generalize the plan to other king steps.
        if board.occupied_co[board.turn].bit_count() == 1:
            pawns = board.pieces(chess.PAWN, not board.turn)
            if pawns:
                rank = 0 if board.turn else 7
                lead = min(pawns, key=lambda sq: (abs(chess.square_rank(sq)-rank), sq))
                target = chess.square(chess.square_file(lead), rank)
                if chess.square_distance(lead, target) <= 3:
                    def distance(m):
                        return chess.square_distance(m.to_square, target)
                    best = min(map(distance, legal))
                    chase = [m for m in legal if distance(m) == best]
                    if len(chase) == 1 and best < chess.square_distance(board.king(board.turn), target):
                        return chase[0], 'race'
    return None


def verify(board, trigger, kind, reply, confidence, clock):
    """The board is the projected position *after* the exact trigger."""
    if not board.is_legal(reply) or board.is_game_over(claim_draw=True):
        return None
    forced = board.legal_moves.count() == 1
    recapture = board.is_capture(reply) and reply.to_square == trigger.to_square
    push = (board.occupied.bit_count() <= 10 and board.piece_type_at(reply.from_square) == chess.PAWN
            and not board.is_capture(reply) and reply.promotion in (None, chess.QUEEN))
    after = board.copy()
    after.push(reply)
    mate = after.is_checkmate()
    if not (forced or recapture or mate or (push and kind in ('race', 'forced'))):
        return None
    if not forced and confidence < (.75 if clock is not None and clock <= 5 else .88):
        return None
    if not mate:
        if after.is_game_over(claim_draw=True):
            return None
        # Decline loose material, promotion races we lose immediately, and mate in one.
        gain = VALUES[board.piece_type_at(reply.to_square) or 0]
        for counter in list(after.legal_moves):
            if counter.promotion:
                return None
            if after.is_capture(counter):
                value = VALUES[after.piece_type_at(counter.to_square) or chess.PAWN]
                if value > gain and (counter.to_square == reply.to_square or value >= 5):
                    return None
            if after.gives_check(counter):
                after.push(counter)
                lost = after.is_checkmate()
                after.pop()
                if lost:
                    return None
    reason = 'mate' if mate else 'forced' if forced else 'recapture' if recapture else 'pawn race'
    return Plan(trigger.uci(), board.fen(), reply.uci(), reason)


def tactical_trigger(board):
    """Consider an exposed piece or a check with very few ways out."""
    from .extension_plans import forcing_check, threats

    targets = threats(board, board.turn)
    takes = list(board.generate_legal_captures(to_mask=targets))
    if takes:
        def profit(move):
            return VALUES[board.piece_type_at(move.to_square)] - VALUES[board.piece_type_at(move.from_square)]
        return max(takes, key=profit), "loose piece"
    for move in board.legal_moves:
        if board.gives_check(move):
            board.push(move)
            try:
                if forcing_check(board) and not board.is_checkmate():
                    return move, "forcing check"
            finally:
                board.pop()
    return None
