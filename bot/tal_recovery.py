"""Tal-only bounded use of the existing neural Search plus static vetoes."""
import time
import chess
from bot.search import Search

class Limit(Exception):
    pass

class TalSearch(Search):
    def choose(self, board, maia_cfg, scfg, opp_rating=None):
        self.calls = 0
        self.deadline = time.monotonic() + float(scfg.get('soft_seconds', 1.))
        self.max_calls = int(scfg.get('max_calls', 4))
        original = len(board.move_stack)
        try:
            return super().choose(board, maia_cfg, scfg, opp_rating)
        except Limit:
            return None, [], 'calculation budget exhausted; retained native selector'
        finally:
            while len(board.move_stack) > original:
                board.pop()

    def _top(self, *args):
        if self.calls >= self.max_calls or time.monotonic() >= self.deadline:
            raise Limit()
        self.calls += 1
        return super()._top(*args)


def king_pressure(board, side):
    king = board.king(not side)
    if king is None:
        return 0
    return sum(len(board.attackers(side, s)) for s in
               chess.SquareSet(chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]))


def safety(board, selected, candidates, cfg):
    """Only complete local vetoes. A soft budget never certifies unknown moves.

    Free hang means an opponent can capture a non-pawn piece and there is no
    legal immediate recapture of that capturer. This is intentionally narrower
    than exchange evaluation. Check or increased king pressure exempts this
    material veto, but never exempts a proved opponent mate in one.
    """
    deadline = time.monotonic()+float(cfg.get('soft_seconds', .02))
    remaining = int(cfg.get('max_nodes', 1024))
    def step():
        nonlocal remaining
        if remaining <= 0 or time.monotonic() >= deadline:
            raise Limit()
        remaining -= 1
    side = board.turn
    old_pressure = king_pressure(board, side)
    values = {chess.PAWN:1, chess.KNIGHT:3, chess.BISHOP:3, chess.ROOK:5, chess.QUEEN:9}
    def material(b):
        return sum(v*(len(b.pieces(t, side))-len(b.pieces(t, not side))) for t,v in values.items())
    initial_material = material(board)
    def reason(move):
        child = board.copy(stack=True); child.push(move)
        if child.is_game_over(claim_draw=False):
            return None
        hang = False
        compensated = child.is_check() or king_pressure(child, side) > old_pressure
        for reply in child.legal_moves:
            step()
            if child.gives_check(reply):
                after = child.copy(stack=True); after.push(reply)
                if after.is_checkmate():
                    return 'opponent_mate_in_one'
            if not compensated and child.is_capture(reply):
                victim = child.piece_type_at(reply.to_square)
                if victim not in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
                    continue
                after = child.copy(stack=True); after.push(reply)
                recapturable = False
                for recapture in after.generate_legal_captures():
                    step()
                    if recapture.to_square == reply.to_square:
                        recapturable = True; break
                if not recapturable and material(after) < initial_material:
                    hang = True
        return 'unrecapturable_piece' if hang else None
    notes = []
    moves = [selected]+[c['move'] for c in candidates if c['move'] != selected]
    try:
        first = reason(selected)
        if first is None:
            return selected, None
        notes.append(first)
        for move in dict.fromkeys(moves[1:]):
            if move in board.legal_moves and reason(move) is None:
                return move, 'static safety: '+first
    except Limit:
        notes.append('budget exhausted; no untested alternative certified safe')
    return selected, 'static safety: '+', '.join(notes)+'; no verified replacement'
