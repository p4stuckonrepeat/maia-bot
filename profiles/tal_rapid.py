"""Short forcing sequences for both presets and Tal Rapid concentration."""
from itertools import islice

import chess

from .extension_tactics import allows_mate, gain, recovery


def forcing_result(checked, credit=0):
    """After a check, verify a mate next turn or a clean major-piece fork.

    Credit is material the defender already banked, net of the checking move.
    A single escape refutes the claim. Skip broad lines entirely.
    """
    defenses = list(islice(checked.legal_moves, 4))
    if not defenses or len(defenses) == 4:
        return None
    targets = 0
    for square in chess.scan_forward(checked.checkers_mask()):
        targets |= checked.attacks_mask(square)
    targets &= (checked.rooks | checked.queens) & checked.occupied_co[checked.turn]
    result = "mate"
    for escape in defenses:
        margin = credit + gain(checked, escape)
        checked.push(escape)
        try:
            if allows_mate(checked):
                continue
            # Recheck legality after each defense, including interpositions,
            # counterchecks, moving the target, and capturing the checker.
            if not targets or not wins_target(checked, targets, margin):
                return None
            result = "fork"
        finally:
            checked.pop()
    return result


def wins_target(board, targets, margin):
    for take in board.generate_legal_captures(to_mask=targets):
        net = gain(board, take) - margin
        if net < 2:
            continue
        board.push(take)
        try:
            if board.is_checkmate():
                return True
            if board.is_stalemate() or board.is_insufficient_material():
                continue
            if net - recovery(board, net) >= 2 and not allows_mate(board):
                return True
        finally:
            board.pop()
    return False


def unstoppable_push(board, runners):
    """Can a pawn reach the seventh rank with no immediate way to stop it?"""
    for push in board.generate_legal_moves(from_mask=runners & board.pawns & board.occupied_co[board.turn]):
        if board.is_capture(push):
            continue
        target = push.to_square + (8 if board.turn else -8)
        promotion = chess.Move(push.to_square, target, promotion=chess.QUEEN)
        board.push(push)
        try:
            if board.piece_at(target) or board.is_game_over():
                continue
            for reply in board.legal_moves:
                # A countercheck or a competing promotion needs deeper analysis.
                if reply.promotion or board.gives_check(reply):
                    break
                board.push(reply)
                saved = not board.is_legal(promotion) or board.is_attacked_by(not board.turn, target)
                board.pop()
                if saved:
                    break
            else:
                return True
        finally:
            board.pop()
    return False


def loses_blockade(board):
    """Beware exchanging the last rooks while an enemy pawn is two steps out."""
    if board.queens or board.occupied.bit_count() > 10 or board.rooks.bit_count() != 2:
        return False
    runners = board.pawns & board.occupied_co[board.turn] & (chess.BB_RANK_6 if board.turn else chess.BB_RANK_3)
    if not runners:
        return False
    for take in board.generate_legal_captures(from_mask=board.rooks, to_mask=board.rooks):
        board.push(take)
        try:
            # Only flag an apparently even exchange. Evaluate every recapture.
            replies = list(board.generate_legal_captures(to_mask=chess.BB_SQUARES[take.to_square]))
            if not replies:
                continue
            for recapture in replies:
                board.push(recapture)
                lost = unstoppable_push(board, runners)
                board.pop()
                if not lost:
                    break
            else:
                return True
        finally:
            board.pop()
    return False


def counterplay(board, earned):
    """Look for a forcing check after a candidate that survived the first pass."""
    for reply in board.legal_moves:
        if not board.gives_check(reply):
            continue
        margin = earned - gain(board, reply)
        board.push(reply)
        danger = forcing_result(board, margin)
        board.pop()
        if danger:
            return danger
    if not earned and loses_blockade(board):
        return "promotion"
    return None


def concentrate(board, moves, weights, reviewed, risky):
    """Favor convincing plans, keeping tactical offers in the distribution."""
    if not reviewed:
        return weights
    total = sum(weights)
    work = board.copy(stack=False)
    dangers, wins = {}, set()
    for i in sorted(reviewed):
        if weights[i] < .01 * total:
            continue
        move = moves[i]
        work.push(move)
        if work.is_check() and forcing_result(work) == "mate":
            wins.add(i)
        elif i not in risky:
            danger = counterplay(work, gain(board, move))
            if danger:
                dangers[i] = danger
        work.pop()
    if wins:
        # Keep the relative frequencies of different mating combinations.
        return [w if i in wins else .003 * w for i, w in enumerate(weights)]
    pool = reviewed - risky
    reliable = pool - dangers.keys()
    if sum(weights[i] for i in reliable) < .20 * total:
        return weights
    result = list(weights)
    for i, danger in dangers.items():
        result[i] *= .015 if danger == "mate" else .18

    # Apply confidence only within reviewed alternatives. A speculative
    # sacrifice already discounted for material risk gets no second penalty.
    top = max(result[i] for i in pool)
    confidence = top / total
    power = .60 + .50 * min(1., confidence / .60)
    original_power = power
    # Confidence is already encoded by Toby and the style head. Avoid
    # squaring their odds again when several plans are still playable.
    if not dangers and not board.is_check() and len(pool) > 1:
        leader = min(pool, key=lambda i: (-result[i], moves[i].uci()))
        best = moves[leader]
        if not best.promotion and not board.is_capture(best) and not board.gives_check(best):
            power *= .24
    mass = sum(weights[i] for i in pool)
    for i in pool:
        ratio = result[i] / top
        result[i] *= ratio ** power
        # Below 5% of the leading weight retain the old, steeper falloff.
        # This keeps weak continuations in order without lifting the whole tail.
        if ratio < .05 and power < original_power:
            result[i] *= (ratio / .05) ** (original_power - power)
    scale = mass / sum(result[i] for i in pool)
    for i in pool:
        result[i] *= scale
    return result
