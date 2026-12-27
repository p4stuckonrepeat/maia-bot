"""Small legal exchange checks for the two Play Bots presets."""
import chess

from .tal_style import _pressure
from .toby_style import VALUES


def gain(board, move):
    victim = board.piece_type_at(move.to_square) or int(board.is_en_passant(move))
    return VALUES[victim] + (VALUES[move.promotion] - 1 if move.promotion else 0)


def captures(board):
    targets = board.occupied_co[not board.turn]
    if board.ep_square is not None:
        targets |= chess.BB_SQUARES[board.ep_square]
    if board.pawns & board.occupied_co[board.turn] & (chess.BB_RANK_7 if board.turn else chess.BB_RANK_2):
        targets |= chess.BB_RANK_8 if board.turn else chess.BB_RANK_1
    return board.generate_legal_moves(to_mask=targets)


def recovery(board, debt):
    """Allow a capture elsewhere. Check whether the recapturing piece also falls."""
    best = 0
    for move in captures(board):
        value = gain(board, move)
        if value <= best:
            continue
        board.push(move)
        target = chess.BB_SQUARES[move.to_square]
        answer = 0
        for counter in board.generate_legal_captures(to_mask=target):
            taken = gain(board, counter)
            board.push(counter)
            returns = max((gain(board, m) for m in board.generate_legal_captures(to_mask=target)), default=0)
            board.pop()
            answer = max(answer, taken - returns)
        board.pop()
        best = max(best, value - answer)
        if best >= debt:
            break
    return best


def compensation(board, debt, sacrifice):
    """After accepting a sacrifice, can the attacker mate or keep a coordinated attack?"""
    pressure, units = _pressure(board, board.turn)
    for check in board.legal_moves:
        if not board.gives_check(check):
            continue
        if debt <= 3 and (sacrifice or (units >= 2 and pressure >= 4)):
            return True
        board.push(check)
        mate = board.is_checkmate()
        board.pop()
        if mate:
            return True
    return False


def exposure(board, earned, *, attacking=False):
    """Board after the proposed move. Return an immediate material risk in pawns."""
    check_square = board.peek().to_square if board.move_stack and board.is_check() else None
    worst = 0
    for reply in captures(board):
        debt = gain(board, reply) - earned
        if debt < 2 or debt <= worst:
            continue
        board.push(reply)
        debt -= recovery(board, debt)
        if attacking and debt >= 2 and compensation(board, debt, reply.to_square == check_square):
            debt = 0
        board.pop()
        worst = max(worst, debt)
    return worst


def knight_fork(board, earned):
    """Check forcing knight jumps that attack a rook or queen as well as the king."""
    defender = not board.turn
    targets = (board.queens | board.rooks) & board.occupied_co[defender]
    if not targets:
        return 0
    checks = chess.BB_KNIGHT_ATTACKS[board.king(defender)]
    for jump in board.generate_legal_moves(from_mask=board.knights, to_mask=checks):
        fork = chess.BB_KNIGHT_ATTACKS[jump.to_square] & targets
        if not fork:
            continue
        net = gain(board, jump) - earned
        board.push(jump)
        loss = 100
        for answer in board.legal_moves:
            balance = net - gain(board, answer)
            board.push(answer)
            # A countercheck or a capture of the knight can change the whole line.
            cost = 0
            if not board.is_check() and answer.to_square != jump.to_square:
                for take in board.generate_legal_captures(chess.BB_SQUARES[jump.to_square], fork):
                    debt = balance + gain(board, take)
                    board.push(take)
                    cost = max(cost, debt - recovery(board, debt))
                    board.pop()
            board.pop()
            loss = min(loss, cost)
            if loss < 2:
                break
        board.pop()
        if 2 <= loss < 100:
            return loss
    return 0


def tal_weights(board, moves, weights):
    """Discourage uncompensated gifts without insisting every attack wins material."""
    work = board.copy(stack=False)
    total = sum(weights)
    losses = []
    for move, weight in zip(moves, weights):
        if weight < .00025 * total:
            losses.append(0)
            continue
        earned = gain(board, move)
        work.push(move)
        plausible = weight >= .002 * total
        loss = exposure(work, earned, attacking=plausible)
        if plausible and loss < 2:
            loss = max(loss, knight_fork(work, earned))
        work.pop()
        losses.append(loss)
    # Don't swap a likely sacrifice or forced loss for a vanishingly rare sideline.
    if sum(w for w, loss in zip(weights, losses) if loss < 2) < .15 * total:
        return weights
    result = []
    for move, w, loss in zip(moves, weights, losses):
        if loss >= 2:
            factor = .46 if loss == 2 else .10 if loss < 5 else .025
            # A high model prior is evidence for deeper compensation beyond this test.
            confidence = min(1., w / (.5 * total))
            if loss >= 3 and not (board.is_capture(move) or board.gives_check(move)):
                confidence = min(confidence, .4)
            w *= factor + (1. - factor) * confidence**2
        result.append(w)
    return result


def hikaru_weights(board, moves, weights, clock):
    """Share some of a quiet favorite's weight with credible, playable alternatives."""
    if board.is_check() or board.occupied.bit_count() <= 3:
        return weights
    ranked = sorted(range(len(moves)), key=lambda i: (-weights[i], moves[i].uci()))
    first = ranked[0]
    best = moves[first]
    total = sum(weights)
    if (weights[first] > .90 * total or board.is_capture(best) or best.promotion
            or board.gives_check(best)):
        return weights
    work = board.copy(stack=False)
    pool = []
    for i in ranked[:5]:
        if weights[i] < max(.04 * total, .08 * weights[first]):
            break
        move = moves[i]
        work.push(move)
        if work.is_checkmate():
            return weights
        earned = gain(board, move)
        safe = (not work.is_stalemate() and exposure(work, earned) < 2
                and knight_fork(work, earned) < 2)
        work.pop()
        if safe:
            pool.append(i)
    if len(pool) < 2 or pool[0] != first:
        return weights
    # Temper only this pool. Leave tail probability and the ordering intact.
    # With real time trouble Toby already spreads its predictions widely.
    pressure = 0. if clock is None else max(0., min(1., (18. - clock)/12))
    power = .82 + .18 * pressure
    before = sum(weights[i] for i in pool)
    softened = [weights[i]**power for i in pool]
    scale = before / sum(softened)
    result = list(weights)
    for i, weight in zip(pool, softened):
        result[i] = weight * scale
    return result
