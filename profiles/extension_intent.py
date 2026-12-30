"""Chrome Play Bots only. Infer ongoing ideas from legally replayed moves."""
import chess

from .extension_plans import ideas, passed
from .extension_tactics import gain
from .tal_rapid import counterplay, forcing_result

VERSION = "chrome-ideas-1"


def live_memory(board, depth):
    """Own preparations that survived intervening moves, newest first."""
    us = board.turn
    enemy = not us
    past = board.copy(stack=2 * depth)
    touched = 0
    plans = []
    for age in range(depth):
        if len(past.move_stack) < 2:
            break
        reply = past.pop()
        touched |= chess.BB_SQUARES[reply.from_square] | chess.BB_SQUARES[reply.to_square]
        m = past.peek()
        a, t = m.from_square, m.to_square
        piece = past.piece_at(t)
        attacks = past.attacks_mask(t) & past.pin_mask(us, t)
        targets = attacks & past.occupied_co[enemy] & ~past.kings & ~past.pawns
        king = past.king(enemy)
        past.pop()
        if not touched & chess.BB_SQUARES[t] and board.piece_at(t) == piece and not m.promotion:
            added = attacks & ~past.attacks_mask(a)
            still = board.attacks_mask(t) & board.pin_mask(us, t)
            targets &= added & still & ~touched & board.occupied_co[enemy]
            zone = chess.BB_KING_ATTACKS[king]
            attack = (king == board.king(enemy) and bool(added & zone & still))
            runner = (piece.piece_type == chess.PAWN and passed(board, us, t)
                      and (t // 8 if us else 7 - t // 8) >= 4)
            if targets or attack or runner:
                plans.append((age, t, targets, attack, runner))
        touched |= chess.BB_SQUARES[a] | chess.BB_SQUARES[t]
    return plans


def continuation(board, move, reason, plans):
    """A second attacker, cashing in an attack, sustained pressure or pawn race."""
    best = 0.
    for age, square, targets, attack, runner in plans:
        hit = targets & chess.BB_SQUARES[move.to_square] and board.is_capture(move)
        reinforce = False
        if targets and square != move.from_square:
            work = board.copy(stack=False)
            work.push(move)
            reinforce = (targets & work.attacks_mask(move.to_square)
                         & work.pin_mask(board.turn, move.to_square)
                         & ~board.attacks_mask(move.from_square)
                         & work.attacks_mask(square) & work.pin_mask(board.turn, square))
        press = attack and (reason == "king attack" or board.gives_check(move))
        advance = runner and square == move.from_square and reason == "passed pawn"
        if hit or reinforce or press or advance:
            best = max(best, (1., .65, .4)[age])
    return best


def consider(name, board, moves, prior, weights, reviewed, clock, bullet, preparations):
    """Let supported plans compete with an overconfident favorite."""
    if len(reviewed) < 2 or board.is_check() or board.occupied.bit_count() <= 6:
        return weights
    first = min(range(len(weights)), key=lambda i: (-weights[i], moves[i].uci()))
    best = moves[first]
    total = sum(weights)
    share = weights[first] / total
    if first not in reviewed or share >= .97 or best.promotion or gain(board, best) >= 3:
        return weights
    if board.move_stack and best.to_square == board.peek().to_square and board.is_capture(best):
        return weights
    work = board.copy(stack=False)
    if board.gives_check(best):
        work.push(best)
        if forcing_result(work):
            return weights
        work.pop()
    hurry = min(1., max(0., (25. - clock) / 20.)) if bullet and clock is not None else 0.
    plans = live_memory(board, 1 if hurry >= .75 else 3)
    confidence = min(1., max(0., (share - .50) / .25))
    if not plans and not confidence:
        return weights
    mass = sum(prior)
    pool = [i for i in sorted(reviewed) if weights[i] > 0 and not moves[i].promotion
            and prior[i] >= .018 * mass and weights[i] >= .002 * total]
    if first not in pool or len(pool) < 2:
        return weights
    reasons = ideas(board, moves, pool, preparations)
    if continuation(board, best, reasons[first], plans):
        return weights
    bids = {}
    for i in pool:
        if i == first:
            continue
        m = moves[i]
        reason = reasons[i]
        if reason in ("repeat", "reversal"):
            continue
        link = continuation(board, m, reason, plans)
        direct = reason in ("threat", "fork", "king attack", "forcing check", "passed pawn")
        strategic = reason in ("pawn break", "knight post")
        if not link and not (confidence and (direct or strategic)):
            continue
        # In sparse endings, controlling one more square near the king
        # can just be a waiting move. Require a target or a forcing check.
        if (reason == "king attack" and board.occupied.bit_count() <= 12
                and not board.queens and not board.gives_check(m)):
            continue
        if not link and board.is_capture(best) and not direct:
            continue
        work.push(m)
        danger = counterplay(work, gain(board, m))
        work.pop()
        if danger:
            continue
        # A rushed player can latch onto a forcing try or finish a plan.
        # Searching for a fresh positional idea is less likely on the flag.
        strength = 1. if direct else .65 * (1. - hurry)
        if name == "tal" and reason in ("king attack", "knight post", "pawn break"):
            strength *= 1.3
        if name == "hikaru" and reason in ("threat", "passed pawn"):
            strength *= 1.2
        support = min(prior[i] / mass, .16)
        bid = confidence * strength * support * (.48 + .42 * hurry)
        bid += link * min(weights[i] / total, support) * (.65 + .45 * hurry)
        if bid:
            bids[i] = min(bid, 3 * weights[i] / total)
    if not bids:
        return weights
    budget = min(.16 * share, .08 + .04 * hurry)
    scale = total * min(1., budget / sum(bids.values()))
    result = list(weights)
    for i, bid in bids.items():
        result[i] += bid * scale
    result[first] -= sum(bids.values()) * scale
    return result
