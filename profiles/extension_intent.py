"""Chrome Play Bots only. Infer ongoing ideas from legally replayed moves."""
import chess

from .extension_plans import ideas, passed, threats
from .extension_tactics import gain, recovery
from .tal_style import _pressure
from .tal_rapid import counterplay, forcing_result

VERSION = "chrome-ideas-1"
STYLE_REVISION = 2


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
            attack = added & zone & still if king == board.king(enemy) else 0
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
        press = False
        if attack and (reason == "king attack" or board.gives_check(move)):
            # An unrelated check is not a continuation of a prepared attack.
            work = board.copy(stack=False)
            work.push(move)
            reached = attack & chess.BB_SQUARES[move.to_square]
            now = work.attacks_mask(move.to_square) & work.pin_mask(board.turn, move.to_square)
            if square == move.from_square:
                press = reached or (attack & now)
            else:
                held = attack & work.attacks_mask(square) & work.pin_mask(board.turn, square)
                before = board.attacks_mask(move.from_square)
                press = held & (reached | (now & ~before))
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


def motif(name, board, after, move):
    """Recognize a player's idea by the change it makes to the board."""
    us, them = board.turn, after.turn
    src, dst = move.from_square, move.to_square
    piece = board.piece_type_at(src)
    if piece == chess.KING or after.is_repetition(2):
        return ""
    if len(board.move_stack) >= 2:
        last = board.move_stack[-2]
        if (last.from_square == dst and last.to_square == src and not after.is_check()
                and not board.is_capture(move) and not board.is_attacked_by(them, src)):
            return ""
    advance = dst // 8 if us else 7 - dst // 8
    king = after.king(them)
    attacks = after.attacks_mask(dst) & after.pin_mask(us, dst)
    if name == "tal":
        if not after.queens and after.occupied.bit_count() <= 12:
            return ""
        ring = chess.BB_KING_ATTACKS[king]
        pressure, units = _pressure(after, us)
        before, _ = _pressure(board, us)
        # A pawn lever against the shelter needs another attacker nearby.
        shelter = ring & after.pawns & after.occupied_co[them]
        if (piece == chess.PAWN and advance >= 4 and attacks & shelter
                and units >= 2 and pressure >= before):
            return "shelter break"
        # Pull a defender away from the king or remove it outright. The
        # attack must already have support and survive the operation.
        if units and pressure >= before and before and after.queens:
            nearby = board.occupied_co[them] & ~board.kings & ~board.pawns
            hit = (attacks & ~board.attacks_mask(src)) | chess.BB_SQUARES[dst]
            for sq in chess.scan_forward(nearby & hit):
                protects = board.attacks_mask(sq) & board.pin_mask(them, sq) & ring
                if (protects and chess.square_distance(sq, king) <= 2
                        and (sq == dst or threats(after, us) & chess.BB_SQUARES[sq])):
                    return "challenge king defender"
        if units < 2 or pressure <= before:
            return ""
        # Count a discovered line even if the piece moving out of the way
        # never attacks the king itself.
        sliders = (after.bishops | after.rooks | after.queens) & after.occupied_co[us]
        for sq in chess.scan_forward(sliders & ~chess.BB_SQUARES[dst]):
            opened = after.attacks_mask(sq) & ~board.attacks_mask(sq)
            if opened & (ring | chess.BB_SQUARES[king]) & ~after.occupied_co[us] & after.pin_mask(us, sq):
                return "opened attacking line"
        if attacks & ring & ~after.occupied_co[us] & ~board.attacks_mask(src):
            return "coordinated king attack"
    else:
        new = threats(after, us) & ~threats(board, us)
        # Counterpunch while resolving a real threat, including a discovered
        # attack by a different piece. A retreat alone earns nothing.
        if (new or after.is_check()) and threats(board, them) and not threats(after, them):
            return "defense with tempo"
        if threats(after, them) & chess.BB_SQUARES[dst]:
            return ""
        defenders = after.attackers_mask(us, dst)
        backed = any(after.pin_mask(us, s) & chess.BB_SQUARES[dst]
                     for s in chess.scan_forward(defenders))
        if (piece == chess.PAWN and advance >= 5 and passed(after, us, dst)
                and backed and not after.piece_at(dst + (8 if us else -8))):
            return "supported passer"
        if (piece == chess.ROOK and advance == 6 and src // 8 != dst // 8
                and attacks & after.occupied_co[them] & ~after.kings
                and (backed or not after.is_attacked_by(them, dst))):
            return "seventh-rank invasion"
        if new & (after.queens | after.rooks) and backed:
            return "supported major-piece threat"
    return ""


def express(name, board, moves, prior, weights, reviewed, clock, bullet, preparations, offers):
    """Move a bounded share from an ordinary favorite to a distinctive plan."""
    result = consider(name, board, moves, prior, weights, reviewed, clock, bullet, preparations)
    if board.is_check() or board.occupied.bit_count() <= 6 or not reviewed:
        return result
    lead = min(range(len(weights)), key=lambda i: (-weights[i], moves[i].uci()))
    best = moves[lead]
    total = sum(result)
    if (lead not in reviewed or weights[lead] >= .97 * total or best.promotion
            or gain(board, best) >= 3 or board.gives_check(best)
            or (board.move_stack and best.to_square == board.peek().to_square and board.is_capture(best))):
        return result
    work = board.copy(stack=10)
    work.push(best)
    favorite = motif(name, board, work, best)
    work.pop()
    hurry = min(1., max(0., (25. - clock) / 20.)) if bullet and clock is not None else 0.
    mass = sum(prior)
    bids = {}
    for i in sorted((reviewed | offers) - {lead}):
        m = moves[i]
        if (m.promotion or prior[i] < .025 * mass or result[i] < .006 * total
                or (favorite and i not in offers)):
            continue
        work.push(m)
        try:
            if i in offers:
                # The exchange pass already checked every costly acceptance.
                # Tal is more willing to invest material for the initiative.
                strength = .85 if name == "tal" else .42
            else:
                idea = motif(name, board, work, m)
                # A generic visual motif is not compensation for a clean
                # immediate material loss. Keep the existing policy weight;
                # withhold only the extra motif transfer, not supported offers.
                earned = gain(board, m)
                if not idea or recovery(work, earned + 3) - earned >= 3:
                    continue
                strength = .55 if name == "tal" else .42
                if idea in ("shelter break", "opened attacking line"):
                    strength *= 1.35
                if idea in ("supported passer", "defense with tempo"):
                    strength *= 1. + .55 * hurry
            if (work.is_stalemate() or work.is_insufficient_material()
                    or counterplay(work, gain(board, m))):
                continue
            bids[i] = strength * min(prior[i] / mass, result[i] / total)
        finally:
            work.pop()
    if not bids:
        return result
    # Count the existing continuity transfer against the same ceiling.
    spent = max(0., weights[lead] - result[lead])
    budget = min(.30 * weights[lead], (.15 if name == "tal" else .12) * total) - spent
    if budget <= 0:
        return result
    # When a real sacrifice competes with an ordinary attacking move, do
    # not let the generic pressure bonus crowd out the tactical idea.
    if name == "tal" and offers.intersection(bids):
        bids = {i: v for i, v in bids.items() if i in offers}
    scale = min(total, budget / sum(bids.values()))
    out = list(result)
    for i, bid in bids.items():
        # Apply the clock after the cap so a strong offer still tapers.
        transfer = scale * bid * (1. - .35 * hurry if i in offers else 1.)
        out[i] += transfer
        out[lead] -= transfer
    return out
