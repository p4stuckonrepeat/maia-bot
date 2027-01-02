"""Off-book preferences and immediate finishes for both Toby presets."""
import math

import chess

from .extension_plans import ideas, threats, passed
from .extension_tactics import allows_mate, captures, continue_offer, exchange_weights, exposure, gain, mating_reply, recovery
from .tal_rapid import checking_mate_next, avoid_forced_mate, concentrate, counterplay, forcing_result
from .tal_style import _material, _pressure
from .toby_style import START_PLY

VERSION = "continuation-10"
TAL_RAPID_VERSION = "tal-rapid-6"
PLAN_START_PLY = 8
REVIEW_FLOOR = .006
FEATURES = {
    "tal": ("pawn_break", "king_pressure", "backward_quiet", "new_threat", "second_target"),
    "hikaru": ("opened_route", "prepared_square", "reinforced_target", "same_piece_again",
               "quiet_reversal", "advanced_pawn", "king_approach"),
}
# Rounded conditional-logit coefficients. See players.fit_extension_play.
COEFFICIENTS = {
    "tal": (.04871, .02476, -.06268, .08982, -.03693),
    "hikaru": (.05250, .12262, .05808, .08821, -.02729, .09174, .02388),
}


# Paired median seconds remaining in Hikaru's 1+0 sample. Start, then
# ten-ply bins centered on 5, 15, ..., 155. Freeze the sparse final tail.
BULLET_CLOCKS = (
    (60., 60.), (59.4, 58.1), (57.4, 55.3), (54.1, 50.7), (49.5, 44.5),
    (44.4, 37.6), (38.6, 30.7), (33.2, 24.3), (27.7, 18.8), (23., 14.8),
    (19.1, 12.), (15.9, 9.3), (12.75, 6.8), (9.6, 5.1), (7.6, 3.7),
    (5.8, 2.3), (5., 2.3),
)


def bullet_clocks(ply, clock, opponent):
    """Toby masks both clock features when either one is missing."""
    if clock is not None and opponent is not None:
        return clock, opponent
    index = min(len(BULLET_CLOCKS)-1, ply/5 if ply < 5 else (ply+5)/10)
    k = min(len(BULLET_CLOCKS)-2, int(index))
    a, b = BULLET_CLOCKS[k:k+2]
    own, other = (x + (y-x)*(index-k) for x, y in zip(a, b))
    return own if clock is None else clock, other if opponent is None else opponent


def recent(board):
    """Keep earlier preparations only while the preparing piece is still there."""
    past = board.copy(stack=6)
    plans = []
    for age, weight in enumerate((1., .6, .35)):
        if len(past.move_stack) < 2:
            break
        past.pop()
        move = past.pop()
        a, t = move.from_square, move.to_square
        if move.promotion or board.piece_at(t) != past.piece_at(a):
            continue
        if any(m.from_square == t or m.to_square == t for m in board.move_stack[-(2*age+1):]):
            continue
        opened = 0 if board.piece_at(a) else chess.BB_SQUARES[a]
        added = board.attacks_mask(t) & ~past.attacks_mask(a)
        plans.append((weight, t, opened, added))
    return plans


def features(name, board, moves):
    """One row per legal choice. Checks and attacked pieces can retreat freely."""
    us = board.turn
    enemy = not us
    plans = recent(board) if name == "hikaru" else ()
    prior = board.move_stack[-2] if len(board.move_stack) >= 2 else None
    targets = board.occupied_co[enemy] & ~board.kings
    valuable = targets & ~board.pawns
    king = board.king(enemy)
    zone = chess.BB_KING_ATTACKS[king] | chess.BB_SQUARES[king]
    ending = board.occupied.bit_count() <= 12
    work = board.copy(stack=False)
    rows = []
    check = board.is_check()
    for m in moves:
        a, t = m.from_square, m.to_square
        piece = board.piece_type_at(a)
        prev = board.attacks_mask(a)
        work.push(m)
        new = work.attacks_mask(t) & ~prev
        checks = work.is_check()
        work.pop()
        quiet = not (board.is_capture(m) or checks or m.promotion or check)
        unforced = quiet and not board.is_attacked_by(enemy, a)
        advance = (t//8 - a//8) * (1 if us else -1)
        if name == "tal":
            rows.append((
                bool(quiet and piece == chess.PAWN and new & board.pawns & targets),
                bool(new & zone and not ending), unforced and advance < 0,
                bool(new & valuable), (new & valuable).bit_count() >= 2,
            ))
            continue
        path = chess.between(a, t) | chess.BB_SQUARES[t]
        opened = support = pressure = again = 0.
        for discount, square, cleared, attacks in plans:
            if square == a:
                again = max(again, discount)
                continue
            if cleared & path:
                opened = max(opened, discount)
            if attacks & chess.BB_SQUARES[t]:
                support = max(support, discount)
            if attacks & new & targets:
                pressure = max(pressure, discount)
        reversal = bool(unforced and prior and a == prior.to_square and t == prior.from_square)
        if reversal:
            opened = support = again = 0.
        rows.append((
            opened, support, pressure, again, reversal,
            piece == chess.PAWN and advance > 0 and (t//8 if us else 7-t//8) >= 5,
            ending and piece == chess.KING and chess.square_distance(t, king) < chess.square_distance(a, king),
        ))
    return rows


def finishes(board, moves, weights, clock, *, rapid=False, conversion=False, urgent=False):
    """Keep multiple supported mating choices and avoid immediate losses."""
    defender = not board.turn
    lone = board.occupied_co[defender].bit_count() == 1
    three = conversion and board.occupied.bit_count() == 3
    major = three and bool(board.queens or board.rooks)
    four = (conversion and lone and board.occupied.bit_count() == 4
            and bool(board.queens or board.rooks))
    if major and not lone:
        # A bare king cannot win. Taking the last enemy rook or queen
        # secures the draw, even outside the shortlist.
        draws = [w if board.is_capture(m) else 0. for m, w in zip(moves, weights)]
        if any(draws):
            return draws, set()
    work = board.copy(stack=12 if lone else False)
    total = sum(weights)
    mates, risks, safe = [], [], []
    # Bound reply checks on crowded boards. Do not penalize a desperate defense
    # unless another plausible move actually survives the same test.
    candidates = sorted((i for i, w in enumerate(weights) if w >= REVIEW_FLOOR * total),
                        key=lambda i: (-weights[i], moves[i].uci()))[:10]
    result = list(weights)
    mating_replies = set()
    for i, move in enumerate(moves):
        if not weights[i]:
            continue
        work.push(move)
        if work.is_checkmate():
            mates.append(i)
        elif lone:
            if work.is_stalemate() or work.is_insufficient_material():
                risks.append(i)
            elif (four and (work.bishops or work.knights)
                  and any(work.generate_legal_captures(to_mask=work.queens | work.rooks))):
                # Taking our only major leaves a lone bishop or knight.
                # A remaining pawn or second major could still win.
                risks.append(i)
            elif work.occupied.bit_count() == 3 and any(work.is_capture(m) for m in work.legal_moves):
                risks.append(i)
            else:
                safe.append(i)
                if move.promotion == chess.QUEEN and not work.is_attacked_by(defender, move.to_square):
                    result[i] *= 3.
                elif work.is_repetition(2) and (work.queens or work.rooks):
                    result[i] *= .18
        elif i in candidates:
            reply = mating_reply(work)
            if reply:
                mating_replies.add(reply)
                risks.append(i)
            elif not (work.is_stalemate() or work.is_insufficient_material()):
                safe.append(i)
        work.pop()
    if sum(weights[i] for i in safe + mates) >= .08 * total:
        # A rare waiting move must not jump ahead of a natural reply just
        # because it fell outside the top ten. Recheck only known mate threats.
        if mating_replies and not mates:
            for i, move in enumerate(moves):
                if i in candidates or not weights[i]:
                    continue
                work.push(move)
                for reply in mating_replies:
                    if not work.is_legal(reply):
                        continue
                    work.push(reply)
                    mate = work.is_checkmate()
                    work.pop()
                    if mate:
                        risks.append(i)
                        break
                work.pop()
        for i in risks:
            result[i] *= .06
    if mates:
        # An immediate legal mate already in the policy support ends the game.
        # Preserve its relative weights when several mates are available.
        mate_mass = sum(weights[i] for i in mates)
        mating = set(mates)
        return [total * (w / mate_mass) if i in mating else 0.
                for i, w in enumerate(weights)], set()
    if three and lone and board.pawns:
        # Against a bare king, prefer an immediately safe major promotion.
        # "safe" excludes stalemate and legal king captures (including a
        # capture of the promoted piece), even for a tiny supported prior.
        promote = {i for i in safe if moves[i].promotion in (chess.QUEEN, chess.ROOK)}
        # In a Bullet scramble favor the safe queen for faster conversion.
        # Never override an immediate mate or a necessary underpromotion.
        if urgent:
            promote = {i for i in promote if moves[i].promotion == chess.QUEEN} or promote
        if promote:
            return [w if i in promote else 0. for i, w in enumerate(result)], set()
    if (major or four) and lone and safe:
        # Avoid stalemate or donating the only major.
        for i in risks:
            result[i] = 0.
    return result, set() if lone else set(safe)


def intent(name, row, capture):
    """Extra preference within the shortlist, separate from the fitted log odds."""
    if name == "tal":
        pawn_break, pressure, backward, threat, double = row
        return min(.48, .18*pawn_break + .36*pressure + .08*threat + .05*double - .15*backward)
    opened, support, pressure, again, reverse, push, approach = row
    return min(.42, .16*opened + .22*support + .26*pressure - .05*again
               + .20*push + .12*approach - .30*reverse + .17*capture)


# Only specific ideas can earn extra variation. A check or a square once
# vacated by this same piece is not, on its own, evidence of a continuation.
BONUS = {
    "tal": {"knight post": .28, "king attack": .42, "fork": .34, "forcing check": .26, "pawn break": .24,
            "threat": .18, "rook file": .14, "development": .10, "passed pawn": .10,
            "prepared": .09, "defense": .08, "castle": .08, "capture": .04},
    "hikaru": {"knight post": .09, "prepared": .34, "fork": .32, "passed pawn": .30, "defense": .23,
               "threat": .22, "forcing check": .19, "rook file": .17, "capture": .15,
               "castle": .11, "development": .11, "pawn break": .09, "king attack": .08},
}


# Cues a player can act on without comparing every reply. A bare check,
# ordinary development or a random pawn move doesn't qualify.
QUICK_IDEAS = {"capture", "fork", "forcing check", "threat", "king attack",
               "pawn break", "passed pawn", "prepared", "defense"}


def scramble_pressure(board, clock):
    """Recent forcing play matters for several turns, even with time left."""
    rush = 0. if clock is None else min(1., max(0., (30. - clock) / 24.))
    if rush == 1.:
        return rush
    # Reconstruct the same urgency on stateless requests and exact retries.
    past = board.copy(stack=12)
    activity = 0.
    for age in range(len(past.move_stack)):
        check = past.is_check()
        move = past.pop()
        if check or past.is_capture(move):
            activity += 1. if age < 6 else .5
    for side in chess.COLORS:
        activity += bool(threats(board, side))
        activity += _pressure(board, side)[1] >= 2
    # A routine exchange in an otherwise quiet position isn't a scramble.
    return min(1., rush + max(0., activity - 2.) / 4.)


# Only transfer weight from the favorite to plans with a concrete target.
# Generic captures, development and checks must stand on their original merits.
PLAN_INTEREST = {
    "tal": {"king attack": 1., "fork": .9, "knight post": .85, "forcing check": .8,
            "pawn break": .75, "threat": .65, "prepared": .4},
    "hikaru": {"prepared": 1., "fork": .9, "passed pawn": .9, "defense": .8,
               "threat": .8, "forcing check": .65, "king attack": .55, "pawn break": .45},
}


def back_plans(name, result, weights, first, reasons, fade, forcing):
    """Let credible minority plans compete without lifting the whole tail."""
    lead = result[first]
    total = sum(weights)
    bids = {}
    for i, idea in reasons.items():
        interest = PLAN_INTEREST[name].get(idea)
        if not interest or weights[i] < .025 * total or result[i] >= lead:
            continue
        # A player may prefer a move they understand even with a clear favorite.
        # Stop well before a fringe idea can become the default.
        bids[i] = interest * min(result[i] * 1.6, (lead - result[i]) * .28)
    wanted = sum(bids.values())
    if not wanted:
        return
    budget = lead * fade * (.08 if forcing else .16)
    scale = min(1., budget / wanted)
    for i, bid in bids.items():
        result[i] += bid * scale
    result[first] -= wanted * scale


def exposed_after_queen_trade(board, move):
    """Can the opposing queen trade here and leave a piece loose after every recapture?"""
    if (board.piece_type_at(move.from_square) != chess.QUEEN
            or board.is_capture(move) or board.gives_check(move)):
        return False
    work = board.copy(stack=False)
    work.push(move)
    target = chess.BB_SQUARES[move.to_square]
    for take in work.generate_legal_captures(from_mask=work.queens, to_mask=target):
        work.push(take)
        try:
            replies = list(work.generate_legal_captures(to_mask=target))
            for reply in replies:
                work.push(reply)
                loose = not work.is_check() and exposure(work, 0, attacking=True) >= 3
                work.pop()
                if not loose:
                    break
            else:
                if replies:
                    return True
        finally:
            work.pop()
    return False


def alternatives(name, board, moves, weights, clock, rows, safe, *, bullet, practice=False):
    """Keep the strongest quiet choices. Vary only toward moves with a reason."""
    if not safe or board.is_check():
        return weights
    total = sum(weights)
    first = min(range(len(moves)), key=lambda i: (-weights[i], moves[i].uci()))
    best = moves[first]
    if first not in safe or best.promotion:
        return weights
    # Eliminate the lottery of tiny, unreviewed sidelines. Never do this
    # when the credible defenses failed tactical screening.
    result = [w if w >= REVIEW_FLOOR * total or m.promotion else 0.
              for w, m in zip(weights, moves)]
    if weights[first] >= .92 * total or (board.is_capture(best) and board.move_stack
                                        and best.to_square == board.peek().to_square):
        return result
    pool = sorted(i for i in safe if result[i] and not moves[i].promotion)
    if len(pool) < 2:
        return result
    marginal = {i for i in pool if i != first and weights[i] < .05 * total}
    reasons = ideas(board, moves, pool, recent(board), marginal=marginal)
    # Keep defensive repetitions available when behind. Don't manufacture
    # variety by bouncing back to a square that was just vacated.
    material = _material(board, board.turn)
    forcing = board.is_capture(best) or board.gives_check(best)
    rush = 0. if clock is None else max(0., min(1., (18. - clock)/12))
    fade = min(1., (.92 - weights[first]/total) / .20)
    spread = (.10 if forcing else .34) * (1. - .75*rush)
    hurry = scramble_pressure(board, clock) if bullet and name == "hikaru" else 0.
    for i in pool:
        reason = reasons[i]
        bonus = BONUS[name].get(reason, 0.)
        share = weights[i]/total
        if reason in ("reversal", "repeat"):
            if reason == "reversal" or material >= 0:
                result[i] *= .28 if share < .50 else .72
        elif not bonus:
            if share < .12 and i != first:
                result[i] *= .25 + .75 * share/.12
        elif share >= .025 and weights[i] >= .045 * weights[first]:
            # Bound the effect of style even when several cues overlap.
            preference = intent(name, rows[i], board.is_capture(moves[i]))
            style = min(.55, bonus + .5 * preference)
            gap = math.log(weights[first]/weights[i])
            result[i] *= math.exp(fade * (style + spread * gap))
    pawn_side = not board.turn
    # In a sparse ending, a supported king capture of an advanced passer is
    # a concrete objective. Do not double-reward a quiet preparation merely
    # because the clock is low; ordinary plan weighting remains intact.
    pawn_rank = chess.square_rank(best.to_square)
    urgent_pawn_capture = (
        name == "hikaru" and bullet and board.occupied.bit_count() <= 10
        and board.piece_type_at(best.from_square) == chess.KING
        and board.piece_type_at(best.to_square) == chess.PAWN
        and board.is_capture(best)
        and (pawn_rank if pawn_side else 7 - pawn_rank) >= 5
        and passed(board, pawn_side, best.to_square)
    )
    if hurry:
        # In a scramble a visible threat or an already prepared follow-up
        # can crowd out the most likely response. Close only part of the gap
        # to the favorite, without lifting the tail or scaling the whole policy.
        for i in pool:
            if (urgent_pawn_capture and reasons[i] == "prepared"
                    and not board.is_capture(moves[i]) and not board.gives_check(moves[i])):
                continue
            if (reasons[i] in QUICK_IDEAS and weights[i] >= .015 * total
                    and weights[i] >= .025 * weights[first] and result[i] < result[first]):
                gap = result[first] / result[i]
                result[i] *= min(6., gap ** (.78 * hurry * fade))
    back_plans(name, result, weights, first, reasons, fade, forcing)
    # No net transfer from risky moves, forced replies or promotions.
    scale = sum(weights[i] for i in pool) / sum(result[i] for i in pool)
    for i in pool:
        result[i] *= scale
    # Style, scramble and minority-plan bonuses can all reward one quiet
    # sideline. Limit their combined effect, keeping the original move live.
    # Return only the excess to the favorite within the same safe pool.
    for i in pool:
        if i == first or weights[i] >= .10 * total or result[i] <= weights[i]:
            continue
        if reasons[i] not in ("prepared", "king attack", "development", "rook file", "castle"):
            continue
        if board.gives_check(moves[i]):
            continue
        # Smoothly release the limit between 5% and 10% model support.
        fade_out = min(1., (.10 - weights[i] / total) / .05)
        excess = max(0., result[i] - 1.65 * weights[i]) * fade_out
        result[i] -= excess
        result[first] += excess
    # The isolated opponent should not promote a defensive queen swap
    # that abandons a piece. Return only the added mass to the safe leader.
    if (practice and name == "hikaru" and bullet and board.ply() >= 24
            and board.occupied.bit_count() >= 20 and board.queens.bit_count() == 2):
        for i in pool:
            if (i != first and reasons[i] == "defense" and result[i] > weights[i]
                    and exposed_after_queen_trade(board, moves[i])):
                result[first] += result[i] - weights[i]
                result[i] = weights[i]
    # In calm positions keep the profile's natural first idea competitive.
    # Only temper added weight for secondary quiet plans. Leave checks,
    # captures, direct threats and last-second scrambles alone.
    if name == "hikaru" and not forcing and hurry < 1.:
        for i in pool:
            if i == first or result[i] <= weights[i] or weights[i] >= .5 * weights[first]:
                continue
            if reasons[i] not in ("prepared", "king attack", "development", "rook file", "castle", "pawn break", "knight post"):
                continue
            if board.is_capture(moves[i]) or board.gives_check(moves[i]):
                continue
            taper = min(1., (.5 - weights[i] / weights[first]) * 4.)
            refund = .65 * (1. - hurry) * taper * (result[i] - weights[i])
            result[i] -= refund
            result[first] += refund
    return result


def clean_pickup(after, earned, last_loss):
    """Report only a clear material pickup, not a routine trade or a race."""
    if earned <= last_loss:
        return 0
    net = earned - recovery(after, earned)
    if net < 3:
        return 0
    # Stay out of tangled exchanges where recovering our own sacrifice
    # or navigating several checks would be needed to justify the grab.
    if any(reply.promotion or gain(after, reply) > earned - 3 for reply in captures(after)):
        return 0
    if net == 3 and any(after.gives_check(reply) for reply in after.legal_moves):
        return 0
    return net


def tactical_focus(board, moves, weights, reviewed, risky, clock, *, bullet, tal_rapid):
    """Shift a fraction of existing mass only for concrete short tactics.

    Proof of a short mating line is stronger evidence than a material count.
    Plausible alternatives retain their relative odds within each group.
    """
    if not reviewed:
        return weights
    total = sum(weights)
    candidates = sorted((i for i in reviewed if weights[i] >= .01 * total),
                        key=lambda i: (-weights[i], moves[i].uci()))
    if not candidates:
        return weights
    hurry = 0. if not bullet else (.5 if clock is None else min(1., max(0., (20.-clock)/17.)))
    work = board.copy(stack=1)
    last_loss = 0
    if work.move_stack:
        last = work.pop()
        last_loss = gain(work, last)
        work.push(last)
    mates, wins, danger = set(), {}, {}
    screened = set()
    for rank, i in enumerate(candidates):
        move = moves[i]
        earned = gain(board, move)
        work.push(move)
        try:
            result = forcing_result(work) if work.is_check() else None
            if result == 'mate':
                mates.add(i)
                continue
            if i in risky:
                continue
            # Don't reward a material grab that walks into a forcing reply.
            # Tal Rapid has already applied its defensive penalties.
            if earned >= 3 or result == 'fork' or (not tal_rapid and rank < 3 and weights[i] >= .06 * total):
                screened.add(i)
                threat = counterplay(work, earned)
                if threat:
                    if not tal_rapid:
                        danger[i] = threat
                    continue
            if result == 'fork':
                wins[i] = .48
            if earned >= 3 and not move.promotion:
                net = clean_pickup(work, earned, last_loss)
                if net >= 3:
                    strength = .78 if net >= 8 else .60 if net >= 5 else .32
                    wins[i] = max(wins.get(i, 0.), strength)
        finally:
            work.pop()
    best = mates or wins.keys()
    if not best and not danger:
        return weights
    if not best and set(danger.values()) == {"mate"}:
        protected = avoid_forced_mate(weights, danger, screened, hurry)
        if protected is not weights:
            return protected
    adjusted = list(weights)
    reliable = set(candidates) - risky - danger.keys()
    if not mates and danger and sum(weights[i] for i in reliable) >= .25 * total:
        for i, threat in danger.items():
            adjusted[i] *= (.12 if threat == 'mate' else .45) + .28 * hurry
    if best:
        pool = sum(adjusted[i] for i in best)
        mass = sum(adjusted)
        share = pool / mass
        # A weak model signal can earn a boost but never a guaranteed move.
        # Avoid further sharpening an already overwhelming favorite.
        limit = .96 if mates else .93
        if share < limit:
            strength = .84 if mates else sum(wins[i]*adjusted[i] for i in best) / pool
            notice = strength * (1.-.52*hurry) * min(1., share/.12)
            target = min(limit, share + notice*(1.-share))
            adjusted = [w * (target/share if i in best else (1.-target)/(1.-share))
                        for i,w in enumerate(adjusted)]
    if adjusted == weights:
        return weights
    scale = total / sum(adjusted)
    return [w * scale for w in adjusted]


def adjust(name, board, moves, weights, clock, *, control=None, extension=False, practice=False):
    result = _adjust(name, board, moves, weights, clock, control=control, extension=extension, practice=practice)
    if len(moves) <= 1:
        return result
    result = avoid_proven_mate(board, moves, weights, avoid_immediate_loss(board, moves, weights, result))
    result = preserve_kpk_conversion(board, moves, result)
    if board.occupied.bit_count() == 4 and board.pawns and board.rooks:
        return rook_pawn_escape(board, moves, result)
    return result


def _kpk_key_square(after, side):
    """Pawn-side king stands on a winning key square, with pawn safe."""
    if after.is_checkmate():
        return True
    if (after.is_stalemate() or after.is_insufficient_material()
            or after.can_claim_threefold_repetition()):
        return False
    if any(after.generate_legal_captures()):
        return False
    pawn, king = chess.msb(after.pawns), after.king(side)
    if not side:
        pawn, king = chess.square_mirror(pawn), chess.square_mirror(king)
    file, rank = chess.square_file(pawn), chess.square_rank(pawn)
    return (0 < file < 7
            and chess.square_rank(king) == rank + (2 if rank <= 3 else 1)
            and abs(chess.square_file(king) - file) <= 1)


def _kpk_direct_draw(after):
    """The bare king can capture the only pawn or is already stalemated."""
    return (after.is_stalemate() or after.is_insufficient_material()
            or any(after.generate_legal_captures()))


def preserve_kpk_conversion(board, moves, weights):
    """Avoid immediately drawn choices only with a supported winning witness.

    For a non-rook pawn, the resulting key-square geometry is a textbook
    sufficient winning condition. The guard excludes near-rule-50 positions,
    and any potential immediate repetition claim invalidates a witness.
    Leave other non-key-square moves and all existing support ratios alone.
    No runtime tablebase or network requirement.
    """
    if (board.occupied.bit_count() != 3 or board.pawns.bit_count() != 1
            or not board.pawns & board.occupied_co[board.turn]
            or board.halfmove_clock >= 25 or board.castling_rights):
        return weights
    pawn = chess.msb(board.pawns)
    if chess.square_rank(pawn) == (6 if board.turn else 1):
        # The existing immediate-promotion guard handles seventh rank.
        return weights
    work = board.copy()
    witness, rejected = False, set()
    for i, (move, weight) in enumerate(zip(moves, weights)):
        if not weight:
            continue
        work.push(move)
        if _kpk_key_square(work, board.turn):
            witness = True
        elif _kpk_direct_draw(work):
            rejected.add(i)
        work.pop()
    if not (witness and rejected):
        return weights
    return [0. if i in rejected else w for i, w in enumerate(weights)]


def rook_pawn_escape(board, moves, weights):
    """Keep the supported pawn capture and other chances against promotion."""
    us = board.turn
    last = chess.BB_RANK_1 if us else chess.BB_RANK_8
    seventh = chess.BB_RANK_2 if us else chess.BB_RANK_7
    if (not board.rooks & board.occupied_co[us]
            or not board.pawns & board.occupied_co[not us] & seventh
            or board.kings & board.occupied_co[not us] & last
            or board.castling_rights or board.halfmove_clock >= 99):
        return weights
    pawn = chess.msb(board.pawns)
    # Capturing the only pawn guarantees at least a draw, even if the
    # enemy king recaptures. Never create support for that capture.
    if not any(w and m.to_square == pawn for m, w in zip(moves, weights)):
        return weights
    target = pawn + (-8 if us else 8)
    promote = chess.Move(pawn, target, chess.QUEEN)
    work = board.copy()
    kept = list(weights)
    for i, move in enumerate(moves):
        if not weights[i] or move.to_square == pawn:
            continue
        work.push(move)
        if work.is_repetition(3):
            work.pop()
            continue
        # The enemy king can take the rook and leave a winning KPK
        # if it clears the promotion square and our king is too far.
        king = work.king(us)
        rook = chess.msb(work.rooks)
        if (rook != target and chess.square_distance(king, target) > 2
                and chess.square_distance(king, pawn) > 1
                and work.is_legal(chess.Move(work.king(not us), rook))):
            kept[i] = 0.
        elif work.is_legal(promote):
            work.push(promote)
            # Exhaustively verified KQvKR subset: queen checks from its
            # promotion rank, its king off that rank, no legal capture.
            if work.is_check() and not any(work.generate_legal_captures()):
                kept[i] = 0.
            work.pop()
        work.pop()
    return kept


def avoid_immediate_loss(board, moves, prior, result):
    """Preserve final odds among escapes. Search the pruned tail only if needed."""
    work = board.copy(stack=False)

    def loses(move):
        work.push(move)
        reply = mating_reply(work)
        work.pop()
        return reply is not None

    rejected = {i for i, w in enumerate(result) if w and loses(moves[i])}
    if not rejected:
        return result
    kept = [0. if i in rejected else w for i, w in enumerate(result)]
    if not any(kept):
        # The shortlist can omit the only defense. Restore supported
        # escapes from the incoming policy without inventing new moves.
        kept = [w if w and i not in rejected and not loses(moves[i]) else 0.
                for i, w in enumerate(prior)]
    if not any(kept):
        return result
    total = sum(result)
    mass = sum(kept)
    return [total * (w / mass) for w in kept]


def avoid_proven_mate(board, moves, prior, result):
    """Do not sacrifice into a proven short mate when a supported escape exists."""
    work = board.copy(stack=False)

    def loses(move):
        work.push(move)
        try:
            return mating_reply(work) is not None or checking_mate_next(work)
        finally:
            work.pop()

    rejected = {i for i, w in enumerate(result) if w and loses(moves[i])}
    if not rejected:
        return result
    kept = [0. if i in rejected else w for i, w in enumerate(result)]
    if not any(kept):
        kept = [w if w and i not in rejected and not loses(moves[i]) else 0.
                for i, w in enumerate(prior)]
    if not any(kept):
        return result
    mass, total = sum(kept), sum(result)
    return [total * w / mass for w in kept]


def _adjust(name, board, moves, weights, clock, *, control=None, extension=False, practice=False):
    prior = weights
    if len(moves) <= 1:
        return weights
    rows = features(name, board, moves) if board.ply() >= PLAN_START_PLY else None
    if board.ply() >= START_PLY:
        coef = COEFFICIENTS[name]
        weights = [w * math.exp(max(-.45, min(.45, sum(c*f for c, f in zip(coef, row)))))
                   for w, row in zip(weights, rows)]
    attacks = set()
    if name == "tal" and rows:
        pressure = FEATURES[name].index("king_pressure")
        attacks = {i for i, row in enumerate(rows) if row[pressure]}
    supported = set() if extension else None
    weights, risky = exchange_weights(board, moves, weights, player=name, attacks=attacks,
                                      supported=supported)
    rapid = name == "tal" and control in (None, "rapid")
    urgent = control == "bullet" and clock is not None and 0 <= clock <= 3
    weights, safe = finishes(board, moves, weights, clock, rapid=rapid,
                             conversion=True, urgent=urgent)
    if rows is not None:
        weights = alternatives(name, board, moves, weights, clock, rows, safe - risky,
                               bullet=control in (None, "bullet"), practice=practice)
    weights = continue_offer(board, moves, weights, safe - risky)
    if rapid:
        weights = concentrate(board, moves, weights, safe, risky)
    bullet = control == "bullet" or (control is None and name == "hikaru")
    focused = tactical_focus(board, moves, weights, safe, risky, clock,
                             bullet=bullet, tal_rapid=rapid)
    if extension and focused is weights and rows is not None and safe:
        from .extension_intent import express
        return express(name, board, moves, prior, weights, safe - risky,
                       clock, bullet, recent(board), supported & safe)
    return focused
