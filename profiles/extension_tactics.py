"""Small legal exchange checks for the two Play Bots presets."""
import chess

from .extension_plans import forcing_check
from .tal_style import _pressure
from .toby_style import VALUES


def mating_reply(board):
    """Check legal checking replies, including discovered checks and promotions."""
    for counter in board.legal_moves:
        if board.gives_check(counter):
            board.push(counter)
            lost = board.is_checkmate()
            board.pop()
            if lost:
                return counter
    return None


def allows_mate(board):
    return mating_reply(board) is not None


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


def has_follow_up(board, *, mate_only=False):
    """Can the offerer force a narrow reply without hanging the checker?"""
    for check in board.legal_moves:
        if not board.gives_check(check):
            continue
        board.push(check)
        follows = board.is_checkmate() if mate_only else forcing_check(board)
        board.pop()
        if follows:
            return True
    return False


def compensation(board, debt, sacrifice):
    """Allow a forcing continuation for a minor sacrifice, or mate at any cost."""
    pressure, units = _pressure(board, board.turn)
    attack = sacrifice or (units >= 2 and pressure >= 4)
    return has_follow_up(board, mate_only=debt > 3 or not attack)


def forcing_offer(board, square):
    """Try accepting on the offered square. A check elsewhere before acceptance
    says nothing about whether the attacker has a continuation afterwards.
    """
    for take in board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        board.push(take)
        # A deflection can uncover a queen capture instead of a check.
        queens = board.queens & board.occupied_co[not board.turn]
        follows = any(board.generate_legal_captures(to_mask=queens)) or has_follow_up(board)
        board.pop()
        if follows:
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


def exchange_weights(board, moves, weights, *, player, attacks=()):
    """Discourage uncompensated gifts without insisting every attack wins material."""
    work = board.copy(stack=False)
    total = sum(weights)
    losses = []
    offers = set()
    for i, (move, weight) in enumerate(zip(moves, weights)):
        if weight < .00025 * total:
            losses.append(0)
            continue
        earned = gain(board, move)
        work.push(move)
        plausible = weight >= .002 * total
        loss = exposure(work, earned, attacking=plausible)
        if plausible and loss < 2:
            loss = max(loss, knight_fork(work, earned))
        if loss >= 2 and weight >= .005 * total and forcing_offer(work, move.to_square):
            offers.add(i)
        work.pop()
        losses.append(loss)
    risky = {i for i, loss in enumerate(losses) if loss >= 2}
    # Don't swap a likely sacrifice or forced loss for a vanishingly rare sideline.
    if sum(w for w, loss in zip(weights, losses) if loss < 2) < .15 * total:
        return weights, risky
    result = []
    for i, (w, loss) in enumerate(zip(weights, losses)):
        if loss >= 2:
            factor = .46 if loss == 2 else .10 if loss < 5 else .025
            # A high model prior is evidence for deeper compensation beyond this test.
            confidence = min(1., w / (.5 * total))
            if loss >= 3 and i not in offers:
                confidence = min(confidence, .4)
            discount = (1. - factor) * (1. - confidence**2)
            # Exchange accounting misses long combinations. Preserve some
            # prior for supported attacking offers and practical counterplay.
            if player == "hikaru" and loss <= 5 and i in offers and w >= .05 * total:
                # A shallow exchange can miss a supported rook deflection.
                # Preserve the idea, but never boost it in the shortlist.
                discount = min(discount, .15)
            elif player == "hikaru" and loss < 5 and i in offers:
                discount *= .35 if w >= .025 * total else .8
            elif i in attacks and i in offers:
                discount *= .55
            w *= 1. - discount
        result.append(w)
    return result, risky
