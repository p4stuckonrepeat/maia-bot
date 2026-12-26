"""Reconstruct intentions from the current game, without shared player state."""
import chess
import numpy as np


def intentions(board):
    """Infer preparations still viable after intervening play, over six own turns."""
    if board.is_check() or len(board.move_stack) < 2:
        return set()
    side = board.turn
    recent = board.copy(stack=12)
    vacated = set()
    plans = set()
    while len(recent.move_stack) >= 2:
        vacated.add(recent.pop().from_square)
        move = recent.pop()
        vacated.add(move.from_square)
        square = move.to_square
        piece = recent.piece_at(move.from_square)
        if square in vacated or not piece or board.piece_at(square) != piece:
            continue
        if piece.piece_type == chess.PAWN:
            # A flank step opens a diagonal even if development is interrupted.
            for src, dst in ((chess.F1, chess.G2), (chess.C1, chess.B2)):
                if not side:
                    src, dst = chess.square_mirror(src), chess.square_mirror(dst)
                if (move.from_square == dst and src not in vacated and board.piece_at(src) == chess.Piece(chess.BISHOP, side)
                        and not board.piece_at(dst)):
                    plans.add(chess.Move(src, dst))
            continue
        # A piece newly supporting a pawn lever must still cover its destination.
        fresh = board.attacks_mask(square) & ~recent.attacks_mask(move.from_square)
        for dest in chess.scan_forward(fresh & ~board.occupied & chess.BB_CENTER):
            step = 8 if side else -8
            if not (chess.BB_PAWN_ATTACKS[side][dest] & board.pawns & board.occupied_co[not side]):
                continue
            for src in (dest-step, dest-2*step):
                if (board.piece_type_at(src) == chess.PAWN and board.color_at(src) == side
                        and recent.piece_at(src) == board.piece_at(src)):
                    plans.add(chess.Move(src, dest))
        # Double on an open file while the first rook holds it.
        if piece.piece_type == chess.ROOK:
            file = chess.BB_FILES[square % 8]
            if file & board.pawns or move.from_square % 8 == square % 8:
                continue
            for rook in chess.scan_forward(board.rooks & board.occupied_co[side] & ~file):
                for dest in chess.scan_forward(board.attacks_mask(rook) & board.attacks_mask(square)
                                                & file & ~board.occupied):
                    plans.add(chess.Move(rook, dest))
    return {m for m in plans if board.is_legal(m) and not board.is_attacked_by(not side, m.from_square)}


def forcing_mates(board, moves, prior, *, fast=False):
    """Prove checking mates in two. Never infer mate from a partial reply list."""
    from bullet_net import mate_next
    if board.halfmove_clock >= 97 or board.ply() < 4 and board.root().fen() == chess.STARTING_FEN:
        return None
    branch = board.copy(stack=False)
    proven = []
    for i, move in enumerate(moves):
        if fast and not prior[i]:
            continue
        if not board.gives_check(move):
            continue
        branch.push(move)
        replies = list(branch.legal_moves)
        if 0 < len(replies) <= (1 if fast else 3) and mate_next(branch, replies):
            proven.append(i)
        branch.pop()
    if not proven:
        return None
    result = prior * 0.
    result[proven] = prior[proven] + 1e-10
    return result / result.sum()


def practical_choices(history, moves, weights, scores, instinct):
    """Only redistribute close, supported alternatives. Preserve refutation mass."""
    from bullet_net import tactical_balance

    board = history.board
    close = (weights > 0) & (scores >= scores.max() - .04)
    if close.sum() < 2:
        return weights
    # Keep the existing odds for tactical outliers and exact conversions.
    for i in np.flatnonzero(close):
        if instinct[i] < .01 and tactical_balance(board, moves[i]) < 0:
            close[i] = False
    if close.sum() < 2:
        return weights
    active = np.flatnonzero(close)
    choices = weights[active].copy()
    for j, i in enumerate(active):
        move = moves[i]
        if scores[i] > .65 and board.halfmove_clock >= 3:
            board.push(move)
            try:
                if history.seen.get(board._transposition_key(), 0):
                    choices[j] *= .25
            finally:
                board.pop()
    result = weights.copy()
    result[active] = choices * (weights[active].sum() / choices.sum())
    return result


def checking_fork(board, move):
    """Test checks that also attack the relocated queen, including discoveries."""
    from bullet_net import material_gain, tactical_balance
    if board.piece_type_at(move.from_square) != chess.QUEEN:
        return False
    gain = material_gain(board, move)
    branch = board.copy(stack=False)
    branch.push(move)
    for reply in branch.legal_moves:
        if not branch.gives_check(reply):
            continue
        branch.push(reply)
        attacked = branch.is_attacked_by(not branch.turn, move.to_square)
        branch.pop()
        if attacked and tactical_balance(branch, reply) >= gain + 3:
            return True
    return False


def guard_queen(board, moves, weights, scores, instinct):
    """Retain a credible alternative to a checking fork, even outside the close band."""
    from bullet_net import tactical_balance
    if not board.queens & board.occupied_co[board.turn] or np.count_nonzero(weights) < 2:
        return weights
    exposed = [i for i in np.flatnonzero(weights) if checking_fork(board, moves[i])]
    if not exposed:
        return weights
    safe = [i for i in np.flatnonzero(weights)
            if i not in exposed and tactical_balance(board, moves[i]) >= 0]
    if not safe:
        return weights
    result = weights.copy()
    # A discovered check can be absent from BOTH policies. When every
    # evasion drops the queen, retain the alternatives already admitted
    # by ordinary review. Protect a winning sacrifice with value support.
    for i in exposed:
        if loses_queen(board, moves[i]) and (scores[i] <= .5 or instinct[safe].sum() > .5):
            result[i] = 0.
    escape = [i for i in safe if scores[i] >= scores.max() - .15]
    result[escape] += result[exposed].sum() * instinct[escape]
    result[exposed] *= max(0., 1. - instinct[escape].sum())
    return result / result.sum()


def loses_queen(board, move):
    """Require a winning capture of the queen after *every* legal evasion."""
    from bullet_net import material_gain, tactical_balance
    gain = material_gain(board, move)
    line = board.copy(stack=False)
    line.push(move)
    target = chess.BB_SQUARES[move.to_square]

    def lost_after(evasion):
        if evasion.from_square == move.to_square:
            return False
        recovered = material_gain(line, evasion)
        line.push(evasion)
        try:
            return any(tactical_balance(line, capture) >= gain + recovered + 3
                       for capture in line.generate_legal_captures(to_mask=target))
        finally:
            line.pop()

    for reply in line.legal_moves:
        if not line.gives_check(reply):
            continue
        line.push(reply)
        try:
            if (line.queens & line.occupied_co[line.turn] & target
                    and line.is_attacked_by(not line.turn, move.to_square)
                    and all(lost_after(m) for m in line.legal_moves)):
                return True
        finally:
            line.pop()
    return False


def quiet_origins(board):
    """Trace each piece to its last quiet step, allowing two intervening turns."""
    recent = board.copy(stack=6)
    origins = {}
    while len(recent.move_stack) >= 2:
        reply = recent.pop()
        if recent.is_capture(reply) or recent.gives_check(reply) or reply.promotion:
            break
        step = recent.pop()
        if (recent.is_check() or recent.is_capture(step) or recent.gives_check(step)
                or recent.is_castling(step) or step.promotion):
            break
        if recent.is_attacked_by(not board.turn, step.from_square):
            break
        if recent.piece_type_at(step.from_square) in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
            origins.setdefault(step.to_square, step.from_square)
    return origins


def knight_outpost(board, target):
    """Look for a pawn-supported outpost that enemy pawns cannot chase."""
    side = board.turn
    rank = chess.square_rank(target)
    if (rank if side else 7 - rank) not in (4, 5):
        return False
    support = board.attackers_mask(side, target) & board.pawns
    if not any(board.pin_mask(side, pawn) & chess.BB_SQUARES[target]
               for pawn in chess.scan_forward(support)):
        return False
    file = chess.BB_FILES[chess.square_file(target)]
    adjacent = chess.shift_left(file) | chess.shift_right(file)
    ahead = chess.BB_ALL << (8 * (rank + 1)) if side else (1 << (8 * rank)) - 1
    return not (board.pawns & board.occupied_co[not side] & adjacent & ahead)


def quiet_route(board, move, origins):
    """Modify the quiet policy vote only when a recent maneuver explains it."""
    src, dst = move.from_square, move.to_square
    side = board.turn
    if src not in origins or board.is_attacked_by(not side, src):
        return 1.
    if dst == origins[src]:
        # A retreat may attack a new target or defend a threatened piece.
        branch = board.copy(stack=False)
        branch.push(move)
        added = branch.attacks_mask(dst) & ~board.attacks_mask(src)
        if added & branch.occupied_co[not side]:
            return 1.
        if any(branch.is_attacked_by(not side, sq)
               for sq in chess.scan_forward(added & branch.occupied_co[side])):
            return 1.
        return .5
    if board.piece_type_at(src) == chess.KNIGHT and knight_outpost(board, dst):
        return 1.5
    return 1.


def quiet_goal(board, move, plans):
    """Look for a concrete reason to give a second choice more weight."""
    side = board.turn
    src, dst = move.from_square, move.to_square
    piece = board.piece_type_at(src)
    if move in plans or board.is_castling(move):
        return True
    home = 0 if side else 7
    if piece in (chess.KNIGHT, chess.BISHOP) and src // 8 == home and dst // 8 != home:
        return True
    if piece == chess.KNIGHT and knight_outpost(board, dst):
        return True
    if piece == chess.ROOK and src % 8 != dst % 8 and not board.pawns & chess.BB_FILES[dst % 8]:
        return True

    after = board.copy(stack=False)
    after.push(move)
    if board.is_attacked_by(not side, src) and not after.is_attacked_by(not side, dst):
        return True
    added = after.attacks_mask(dst) & after.pin_mask(side, dst) & ~board.attacks_mask(src)
    enemy = after.occupied_co[not side]
    targets = enemy if piece == chess.PAWN else enemy & ~board.pawns
    if added & targets:
        return True
    # Cover a threatened piece or stop an enemy minor from entering.
    for sq in chess.scan_forward(added & after.occupied_co[side]):
        if after.is_attacked_by(not side, sq):
            return True
    if piece == chess.PAWN:
        minors = enemy & (board.bishops | board.knights)
        return any(after.generate_legal_moves(from_mask=minors, to_mask=added & ~after.occupied))
    return False


def plausible_idea(board, move, plans):
    """Check that the fast policy has a reason to consider a move."""
    from practice_rules import quiet_return
    return (not move.promotion and not quiet_return(board, move)
            and (board.is_capture(move) or board.gives_check(move) or quiet_goal(board, move, plans)))


def omitted_idea(board, moves, selected, raw, plans):
    """Give the best omitted Bullet suggestion one slot in tactical review."""
    from bullet_net import tactical_balance
    from practice_rules import allows_mate
    for i in np.argsort(-raw):
        if raw[i] < .04:
            break
        move = moves[i]
        if (i not in selected and plausible_idea(board, move, plans)
                and not allows_mate(board, move) and tactical_balance(board, move) >= -1):
            return i
    return None


def first_impression(board, moves, weights, scores, strategic, raw, plans, pressure):
    """Mix a quick decision with the reviewed one, keeping tactical exclusions."""
    from bullet_net import tactical_balance

    best = int(scores.argmax())
    if (board.is_check() or scores[best] < .42 or np.count_nonzero(weights) < 2
            or not np.isfinite(scores).all() or moves[best].promotion
            or tactical_balance(board, moves[best]) >= 2):
        return weights

    # The fast model can notice a plan independently of the position
    # model. Its original probability limits how much it can contribute.
    gap = scores[best] - scores
    viable = (weights > 0) & (scores > .34) & (gap < .20) & (raw >= .03)
    quick = np.zeros_like(weights)
    for i in np.flatnonzero(viable):
        move = moves[i]
        if not plausible_idea(board, move, plans):
            continue
        balance = tactical_balance(board, move)
        if balance < -1 or (balance == -1 and strategic[i] < .035):
            continue
        # Fade out suggestions near the safety boundary. A pawn gambit
        # requires independent support and gets less weight.
        trust = min(1., (scores[i] - .34) / .06, (.20 - gap[i]) / .05)
        quick[i] = raw[i] * trust * (.5 if balance < 0 else 1.)

    # Near ties already reflect the positional policy. Ease the quick
    # vote in as a plausible idea falls further behind on review.
    scope = np.clip((gap[quick > 0].max(initial=0.) - .04) / .04, 0., 1.)
    if not scope:
        return weights
    # Only the supported part of the unfiltered policy participates.
    # Preserve the reviewed mass, which need not have been normalized.
    mix = (.4 + .45 * pressure) * scope
    return weights * (1. - mix * quick.sum()) + mix * weights.sum() * quick


def plan_vote(board, moves, safe, strategic, raw, plans, route, share):
    """Use recent play to distinguish credible alternatives from weak suggestions."""
    vote = strategic[safe].copy()
    if raw is None:
        return vote
    # Compare predictions on the same set. A lot of the raw model's mass
    # can be on captures that were never eligible for this vote.
    context = raw[safe]
    context_mass = context @ share
    if context_mass <= 0:
        return vote
    leader = int(np.argmax(vote * share))
    joint = np.sqrt(vote * context * ((vote @ share) / context_mass))
    for j, i in enumerate(safe):
        if j == leader or route[j] < 1:
            continue
        if joint[j] > vote[j] and .02 <= vote[j] < vote[leader] and raw[i] >= .04:
            # The context model can back a plan without making it the
            # automatic favorite or reviving a suggestion with tiny odds.
            if quiet_goal(board, moves[i], plans):
                vote[j] = min(joint[j], 2 * vote[j], vote[leader])
        elif joint[j] < vote[j] and vote[j] < .12 and raw[i] < .04:
            if not quiet_goal(board, moves[i], plans):
                vote[j] = joint[j]
    return vote


def quiet_preferences(board, moves, weights, scores, strategic, *, seconds=15.,
                      raw=None, plans=frozenset()):
    """Blend safe, quiet alternatives with recent maneuvers and position preferences."""
    from bullet_net import tactical_balance
    from practice_rules import quiet_return

    if board.is_check() or seconds <= 10:
        return weights
    eligible = [i for i, move in enumerate(moves)
                if weights[i] and scores[i] >= scores.max() - .04
                and not (move.promotion or board.is_capture(move) or board.gives_check(move)
                         or quiet_return(board, move))]
    if len(eligible) < 2:
        return weights
    safe = [i for i in eligible if tactical_balance(board, moves[i]) >= 0]
    if len(safe) < 2:
        return weights
    # Taper the vote at the edge of the close band. Only each move's
    # participating share is redistributed, so the total stays constant.
    share = np.clip((.04 - (scores.max() - scores[safe])) / .02, 0., 1.)
    origins = quiet_origins(board)
    route = np.array([quiet_route(board, moves[i], origins) for i in safe])
    vote = plan_vote(board, moves, safe, strategic, raw, plans, route, share) * share * route
    if not vote.sum():
        return weights
    pool = weights[safe] * share
    mix = .75 * min(1., (seconds - 10.) / 5.)
    result = weights.copy()
    result[safe] += mix * (pool.sum() * vote / vote.sum() - pool)
    return result
