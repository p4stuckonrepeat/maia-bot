"""Small legal exchange checks for the two Play Bots presets."""
import chess

from .extension_plans import forcing_check, passed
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


def forcing_offer(board, square, earned=0, *, strict=False):
    """Check forcing offers; optionally reject a clean alternative acceptance."""
    found = False
    for take in board.generate_legal_captures(to_mask=chess.BB_SQUARES[square]):
        debt = gain(board, take) - earned
        board.push(take)
        try:
            queens = board.queens & board.occupied_co[not board.turn]
            if any(board.generate_legal_captures(to_mask=queens)) or has_follow_up(board):
                if not strict:
                    return True
                found = True
            elif strict and debt >= 2 and debt - recovery(board, debt) >= 2:
                return False
        finally:
            board.pop()
    return found


def practical_follow_up(board, square, chase=0, *, candidate=None):
    """After acceptance, look for a concrete second move, even a non-check."""
    us = board.turn
    enemy = not us
    king = board.king(enemy)
    majors = (board.rooks | board.queens) & board.occupied_co[enemy]
    for move in (board.legal_moves if candidate is None else (candidate,)):
        dest = move.to_square
        pawn = board.piece_type_at(move.from_square) == chess.PAWN
        rank = chess.square_rank(dest) if us else 7 - chess.square_rank(dest)
        if pawn and rank == 5 and dest == square and board.is_capture(move):
            # A recapture deep in the king shelter attacks another piece.
            victims = board.occupied_co[enemy] & ~board.pawns & ~board.kings
            if (chess.square_distance(dest, king) <= 2
                    and chess.BB_PAWN_ATTACKS[us][dest] & victims):
                return True
        push = pawn and rank == 6 and chess.square_distance(dest, square) <= 1
        check = bool(majors) and board.gives_check(move)
        # A sacrifice can open a file to develop a rook with tempo against
        # the same queen that the offered piece was attacking.
        rook = (chase and board.piece_type_at(move.from_square) == chess.ROOK
                and not board.is_capture(move)
                and not board.pawns & board.occupied_co[us] & chess.BB_FILES[chess.square_file(dest)]
                and chess.BB_FILES[chess.square_file(dest)] & chase
                and not board.attacks_mask(move.from_square) & chase)
        if not push and not check and not rook:
            continue
        board.push(move)
        try:
            if board.is_stalemate() or board.is_insufficient_material():
                continue
            if (rook and board.attacks_mask(dest) & chase
                    and board.is_attacked_by(us, dest)
                    and not board.attackers_mask(enemy, dest) & ~board.queens):
                return True
            if push and passed(board, us, dest) and not board.is_pinned(us, dest):
                promotion = dest + (8 if us else -8)
                if (not board.piece_at(promotion)
                        and not any(board.generate_legal_captures(to_mask=chess.BB_SQUARES[dest]))):
                    return True
            if check and board.checkers_mask() & chess.BB_SQUARES[dest]:
                if any(board.generate_legal_captures(to_mask=chess.BB_SQUARES[dest])):
                    continue
                # A fork or a skewer through the king onto a rook or queen.
                targets = majors & board.occupied_co[enemy] & (board.rooks | board.queens)
                for target in chess.scan_forward(targets):
                    # A queen check that also hits a protected rook does not
                    # explain a sacrifice. The checked king may have to move.
                    if (VALUES[board.piece_type_at(dest)] > VALUES[board.piece_type_at(target)]
                            and board.attackers_mask(enemy, target) & ~board.kings):
                        continue
                    if board.attacks_mask(dest) & chess.BB_SQUARES[target]:
                        return True
                    between = chess.between(dest, target) & board.occupied
                    if between == chess.BB_SQUARES[king] and board.attacks_mask(dest) & between:
                        return True
        finally:
            board.pop()
    return False


def practical_offer(board, square, earned):
    """Require a plan after every costly capture, not just a cooperative one."""
    found = False
    chase = board.attacks_mask(square) & board.queens & board.occupied_co[board.turn]
    for reply in captures(board):
        debt = gain(board, reply) - earned
        if debt < 2:
            continue
        board.push(reply)
        try:
            if debt - recovery(board, debt) < 2:
                continue
            target = chase & board.queens & board.occupied_co[not board.turn]
            if reply.to_square != square or not practical_follow_up(board, square, target):
                return False
            found = True
        finally:
            board.pop()
    return found


def continue_offer(board, moves, weights, reviewed):
    """Recover an accepted offer from real history, never from a guessed reply."""
    if len(board.move_stack) < 2 or not reviewed or board.is_check():
        return weights
    offer, take = board.move_stack[-2:]
    if offer.to_square != take.to_square or offer.promotion or take.promotion:
        return weights
    work = board.copy(stack=2)
    work.pop()
    debt = gain(work, take)
    if debt < 2:
        return weights
    square = take.to_square
    chase = work.attacks_mask(square) & work.queens & work.occupied_co[work.turn]
    chase &= board.queens & board.occupied_co[not board.turn]
    work.pop()
    debt -= gain(work, offer)
    if debt < 2 or debt > 5 or debt - recovery(board.copy(stack=False), debt) < 2:
        return weights
    total = sum(weights)
    if max(weights) >= .85 * total:
        return weights
    after = board.copy(stack=False)
    result = list(weights)
    for i in sorted(reviewed):
        if weights[i] >= .04 * total and practical_follow_up(after, square, chase, candidate=moves[i]):
            result[i] *= 1.65
    if result == weights:
        return weights
    scale = total / sum(result)
    return [w * scale for w in result]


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


def exchange_weights(board, moves, weights, *, player, attacks=(), supported=None):
    """Discourage uncompensated gifts without insisting every attack wins material."""
    work = board.copy(stack=False)
    total = sum(weights)
    losses = []
    offers = set()
    practical = set()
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
        if loss >= 2 and weight >= .005 * total and forcing_offer(work, move.to_square, earned, strict=player == "hikaru"):
            offers.add(i)
        if (2 <= loss <= 5 and weight >= .04 * total
                and (work.is_check() or earned or i in offers
                     or work.attacks_mask(move.to_square) & work.queens & work.occupied_co[work.turn])
                and practical_offer(work, move.to_square, earned) and not allows_mate(work)):
            practical.add(i)
        work.pop()
        losses.append(loss)
    # Keep the risk label for every safety check. The Chrome policy may
    # separately recognize an offer with a tested reply after acceptance.
    if supported is not None:
        supported.update(practical)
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
            # Restore part of the model prior. Still mark the move risky:
            # it must not receive a second bonus for being an attack.
            if i in practical:
                discount = min(discount, .12 if player == "tal" else .18)
            w *= 1. - discount
        result.append(w)
    return result, risky
