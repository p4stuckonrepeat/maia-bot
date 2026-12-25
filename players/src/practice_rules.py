"""Small profile-specific decisions for local practice."""
import math
import chess
import numpy as np

def finish_mate(board: chess.Board, selected: chess.Move) -> chess.Move:
    """Finish an available mate in one. Preserve the selected move if it mates."""
    for move in [selected]+[m for m in board.legal_moves if m!=selected]:
        if not board.gives_check(move):
            continue
        board.push(move)
        try:
            if board.is_checkmate():
                return move
        finally:
            board.pop()
    return selected

def bullet_tail(seconds: float, base: float, clock: float, knee_units: float = 2.) -> float:
    """Compress only upper-tail delays; reserve more time in the final quarter."""
    unit=base/60
    knee=unit*(1 if clock<base/4 else knee_units)
    if seconds<=knee:
        return seconds
    return knee + unit*math.log1p((seconds-knee)/unit)

def decision_delay(seconds: float, base: float, clock: float, phase: str,
                   familiar: bool, recapture: bool, forced: bool,
                   uncertainty: float, config: dict) -> float:
    """Adjust a sampled delay without taking another draw or changing game pace."""
    if phase == 'opening' and not recapture and not forced:
        key = 'familiar_time_scale' if familiar else 'opening_time_scale'
        seconds *= config.get(key, 1.)
    if not recapture and not forced:
        # The existing residual model already responds to low clocks.
        # Avoid the old three-second plateau when the decision bonus applies.
        extra = config.get('decision_time_scale', 0.) * uncertainty
        if clock < base * config.get('scramble_below', 0.):
            extra += config.get('pressure_time_scale', 0.)
        seconds *= 1 + extra
    if config.get('bullet_tail') and phase != 'opening':
        knee = config.get('bullet_knee_units', 2.)
        seconds = bullet_tail(seconds, base, clock, knee)
    return min(clock * .35, seconds)


def practice_delay(seconds, base, clock, uncertainty, forced, recapture):
    """Target elapsed time on the board, including network and search time."""
    if clock <= 3:
        return 0.
    if base <= 120:
        # Keep a reserve for the rest of the bullet game.
        budget = min(base / 30, clock / 15)
    else:
        budget = min(base / 30, clock / 12)
    if forced:
        budget = min(budget, .55)
    elif recapture and uncertainty < .25:
        budget = min(budget, base / 150)
    else:
        budget *= .55 + .45 * uncertainty
    # Compress long pauses smoothly without piling moves up at a hard cap.
    return budget * math.tanh(seconds / budget)


def quiet_return(board, move):
    """Spot an immediate change of mind without discouraging tactical retreats."""
    if len(board.move_stack) < 2 or board.is_check():
        return False
    last = board.move_stack[-2]
    if (move.from_square != last.to_square or move.to_square != last.from_square
            or board.is_capture(move) or board.gives_check(move)
            or board.is_attacked_by(not board.turn, move.from_square)):
        return False
    before = board.copy(stack=2)
    before.pop()
    before.pop()
    return not (before.is_check() or before.is_capture(last) or before.gives_check(last)
                or last.promotion or before.is_castling(last))


def plan_weights(board, moves, q, comparable, strength):
    """Redistribute only quiet, close choices around persistent pawn targets."""
    if board.is_check():
        return q
    eligible = [i for i, m in enumerate(moves)
                if q[i] and comparable[i]
                and not (board.is_capture(m) or m.promotion or board.gives_check(m)
                         or board.is_castling(m)
                         or board.is_attacked_by(not board.turn, m.from_square))]
    if len(eligible) < 2:
        return q

    side = board.turn
    own = board.pieces_mask(chess.PAWN, side)
    enemy = board.pieces_mask(chess.PAWN, not side)
    targets = []
    # Reinforce an existing attack on a pawn without pawn protection.
    for sq in chess.scan_forward(enemy):
        if not (board.attackers_mask(not side, sq) & enemy):
            count = board.attackers_mask(side, sq).bit_count()
            if count:
                targets.append((sq, count, False))
    # Advanced passers stay relevant even after intervening moves or exchanges.
    for sq in chess.scan_forward(own):
        rank = chess.square_rank(sq)
        if (rank if side else 7-rank) < 4:
            continue
        files = chess.BB_FILES[chess.square_file(sq)]
        files |= chess.shift_left(files) | chess.shift_right(files)
        ahead = chess.BB_ALL << (8*(rank+1)) if side else (1 << (8*rank))-1
        if not enemy & files & ahead:
            targets.append((sq, board.attackers_mask(side, sq).bit_count(), True))
    if not targets:
        return q

    factors = []
    for i in eligible:
        move = moves[i]
        board.push(move)
        try:
            progress = 0
            for sq, count, passer in targets:
                advancing = passer and move.from_square == sq
                dest = move.to_square if advancing else sq
                support = board.attackers_mask(side, dest).bit_count()
                if advancing and board.is_attacked_by(not side, dest) and not support:
                    continue
                progress += support - count + int(advancing)
            factors.append(strength ** max(-1, min(1, progress)))
        finally:
            board.pop()
    result = q.copy()
    adjusted = q[eligible] * factors
    result[eligible] = adjusted * (q[eligible].sum() / adjusted.sum())
    return result


def bullet_pressure(ply, remaining=None):
    """Continuous scramble weight for a clock fraction or a clockless request."""
    if remaining is not None:
        # Ease from normal to scramble play between 30s and 3s at 1+0.
        t = min(1., max(0., (.50 - remaining) / .45))
        return t * t * (3 - 2 * t)

    # Least-squares logistic fit to the same weights on the 2,563 archived
    # Caruana clocks. The archive caps its ply feature at 120.
    return 1 / (1 + math.exp((87 - min(ply, 120)) / 13))


def positional_choices(board, moves, q, comparable, exponent):
    """Allow alternative quiet plans and reward following through on recent threats."""
    if board.is_check() or len(board.move_stack) < 2:
        return q
    side = board.turn
    quiet = [i for i, move in enumerate(moves)
             if q[i] and comparable[i] and not move.promotion
             and not board.is_capture(move) and not board.gives_check(move)
             and not board.is_castling(move)]
    if len(quiet) < 2:
        return q

    # Find enemy pieces still attacked by a piece we developed or moved recently.
    targets = 0
    for recent in board.move_stack[-2:-7:-2]:
        if board.color_at(recent.to_square) == side:
            targets |= board.attacks_mask(recent.to_square)
    targets &= board.occupied_co[not side] & ~board.kings
    # An attacked piece can be moved, defended, or shielded from the last move.
    threats = board.attacks_mask(board.peek().to_square) & board.occupied_co[side]
    threats &= ~board.pawns
    goals = chess.scan_forward(threats or targets)
    support = {sq: board.attackers_mask(side, sq).bit_count() for sq in goals}

    # Keep the original ranking when a piece is under attack. Only broaden
    # choices in calmer positions, before applying profile-specific bonuses.
    weights = q[quiet].copy() if threats else q[quiet] ** exponent
    for j, i in enumerate(quiet):
        if not support:
            break
        move = moves[i]
        board.push(move)
        try:
            for square, count in support.items():
                dest = move.to_square if square == move.from_square else square
                protected = threats and not board.is_attacked_by(not side, dest)
                reinforced = dest == square and board.attackers_mask(side, dest).bit_count() > count
                if protected or reinforced:
                    weights[j] *= 1.5
                    break
        finally:
            board.pop()

    result = q.copy()
    result[quiet] = weights * (q[quiet].sum() / weights.sum())
    return result


def bullet_choices(board, moves, weights, pressure):
    """Distinguish routine exchanges, loose pieces and forcing play in bullet."""
    if board.is_check() or board.ply() < 12:
        return weights
    side = board.turn
    last = board.peek() if board.move_stack else None
    plausible = weights >= weights.max() * .25
    safe, loose, trades = [], [], []
    minor = (chess.KNIGHT, chess.BISHOP)
    for i, move in enumerate(moves):
        if not weights[i] or move.promotion or board.gives_check(move):
            continue
        capture = board.is_capture(move)
        if capture:
            if not plausible[i] or (last and move.to_square == last.to_square):
                continue
            a = board.piece_type_at(move.from_square)
            b = board.piece_type_at(move.to_square)
            if a != b and not (a in minor and b in minor):
                continue
        board.push(move)
        try:
            if capture:
                if any(board.generate_legal_captures(to_mask=chess.BB_SQUARES[move.to_square])):
                    trades.append(i)
                continue
            targets = board.occupied_co[side] & (board.knights | board.bishops | board.rooks | board.queens)
            exposed = any(not board.is_attacked_by(side, reply.to_square)
                          for reply in board.generate_legal_captures(to_mask=targets))
            if exposed:
                loose.append(i)
            elif plausible[i]:
                safe.append(i)
        finally:
            board.pop()
    if not safe or not (loose or trades):
        return weights
    # Redistribute only within this group. Keep forcing moves and long shots intact.
    adjusted = weights.copy()
    adjusted[loose] *= .25 + .6 * pressure
    adjusted[trades] *= .8 + .2 * pressure
    adjusted[safe] *= 1 + (weights.sum() - adjusted.sum()) / weights[safe].sum()
    return adjusted


def allows_mate(board: chess.Board, move: chess.Move) -> bool:
    """Check legal replies, restoring the caller's full board history."""
    board.push(move)
    try:
        for reply in board.legal_moves:
            if not board.gives_check(reply):
                continue
            board.push(reply)
            try:
                if board.is_checkmate():
                    return True
            finally:
                board.pop()
        return False
    finally:
        board.pop()


def avoid_mate_in_one(board: chess.Board, moves: list[chess.Move],
                      weights: np.ndarray) -> np.ndarray:
    """Preserve the relative odds of moves that avoid an immediate mate."""
    safe = weights.copy()
    for i in np.flatnonzero(weights):
        if allows_mate(board, moves[i]):
            safe[i] = 0.
    if safe.any():
        return safe / safe.sum()
    # A rare defensive move may have fallen just below the sampling cutoff.
    # The shortlist is already sorted by the player's policy.
    for i in np.flatnonzero(weights == 0):
        if not allows_mate(board, moves[i]):
            safe[i] = 1.
            return safe
    return weights
