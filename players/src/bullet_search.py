"""Small, batched lookahead using the two bundled Caruana networks."""
from copy import copy

import chess
import numpy as np

from bullet_endings import distance, supported, technique
from bullet_plans import (first_impression, forcing_mates, guard_queen, intentions, omitted_idea,
                          practical_choices, quiet_preferences)
from encoding import legal_indices, planes
from practice_rules import allows_mate, quiet_return


def child(history, move, *, stack=False):
    branch = copy(history)
    branch.board = history.board.copy(stack=stack)
    branch.snaps = history.snaps[-7:]
    branch.seen = history.seen.copy()
    branch.push(move)
    return branch


def predict(net, branches, replies=False):
    """Return expected points for the side to move and optional policy logits."""
    boards, meta = map(np.stack, zip(*(branch.record() for branch in branches)))
    values, *policy = net.run(['v', 'p'] if replies else ['v'], {'x': planes(boards, meta)})
    values = values.astype(np.float64)
    wdl = np.exp(values - values.max(axis=1, keepdims=True))
    points = (wdl[:, 0] + .5 * wdl[:, 1]) / wdl.sum(axis=1)
    return points, policy[0] if replies else None


def evaluate(bot, history, moves, deep):
    """Compare candidates and check a bounded set of plausible refutations."""
    branches = [child(history, move) for move in moves]
    expected, logits = predict(bot.net, branches, deep)
    scores = 1 - expected
    continuations, parents = [], []
    for i, branch in enumerate(branches):
        board = branch.board
        if board.is_checkmate():
            scores[i] = 1.
        elif (board.is_stalemate() or board.is_insufficient_material() or board.is_fifty_moves()
              or branch.seen[board._transposition_key()] >= 3):
            scores[i] = .5
        elif deep:
            parents.append(i)
    # A quiet, high-value candidate can hide a forcing reply. Check the
    # expected continuation of the two leaders and reserve at most two
    # more slots for credible checks, captures and promotions elsewhere.
    threats = []
    for rank, i in enumerate(sorted(parents, key=lambda i: -scores[i])):
        if scores[i] < scores.max() - .22:
            break
        branch = branches[i]
        replies, indices = legal_indices(branch.board, bot.cfg['king_takes_rook'])
        policy = logits[i, indices]
        order = np.argsort(-policy, kind='stable')[:3]
        principal = rank < 2 and scores[i] >= scores.max() - .09
        if principal:
            continuations.append((i, child(branch, replies[order[0]])))
        alternatives = order[1:] if principal else order
        for j in alternatives:
            reply = replies[j]
            gap = float(policy[order[0]] - policy[j])
            if gap > 2.5:
                break
            check = branch.board.gives_check(reply)
            if check or reply.promotion or branch.board.is_capture(reply):
                threats.append((gap - float(check), i, reply))
                break
    for _, i, reply in sorted(threats)[:2]:
        continuations.append((i, child(branches[i], reply)))
    if continuations:
        replies, _ = predict(bot.net, [branch for _, branch in continuations])
        reviewed = {}
        for (i, branch), value in zip(continuations, replies):
            board = branch.board
            if board.is_checkmate():
                scores[i] = 0.
                value = 0.
            elif board.is_game_over() or branch.seen[board._transposition_key()] >= 3:
                value = .5
            reviewed[i] = min(value, reviewed.get(i, 1.))
        for i, value in reviewed.items():
            # Never average a refutation away with a cooperative response.
            scores[i] += (.8 if value < scores[i] else .2) * (value - scores[i])
    return scores


def decision_pressure(board, strategic, instinct, seconds):
    """Estimate how hard this decision is from information available before play."""
    ambiguity = np.clip((.85 - strategic.max()) / .5, 0., 1.)
    # Total variation between the two move distributions. Agreement on an
    # obvious response should keep play precise even against a strong player.
    disagreement = 1. - np.minimum(strategic, instinct).sum()
    urgency = np.clip((30. - seconds) / 25., 0., 1.)
    # Only use the history shared by the practice board and extension. Avoid
    # storing form on the Bot object, which serves multiple games at once.
    recent = board.copy(stack=6)
    checks = int(recent.is_check())
    while len(recent.move_stack) >= 2:
        recent.pop()
        recent.pop()
        checks += int(recent.is_check())
    return min(1., .53 * ambiguity + .28 * disagreement + .24 * urgency
               + .06 * min(2, checks))


def sample_weights(prior, scores, pressure=0., ending=0., technique=None):
    """Apply a mild value preference, then screen out major losses."""
    if not np.isfinite(scores).all():
        return prior / prior.sum()
    gap = scores.max() - scores
    # Value estimates are noisy in bullet. Penalize small differences less
    # than clear refutations, especially when short of time.
    penalty = (2. - 1.6 * pressure) * np.maximum(0., gap - .012)
    penalty += 5. * np.maximum(0., gap - .105)
    # Narrow the choice gradually as the board empties. A single inaccurate
    # king move in a pawn ending can reverse the result.
    penalty += 38. * (ending if technique is None else technique) * np.maximum(0., gap - .012)
    weights = prior * np.exp(-penalty)
    cutoff = (1. - ending) * (.15 + .07 * pressure) + ending * .085
    weights[gap > cutoff] = 0.
    return weights / weights.sum()


def player_weights(prior, scores, pressure, confidence, strategic, ending):
    """Let the Caruana policy guide the final choice among tactical candidates."""
    # The shortlist already blends both networks. Temper that blend before
    # restoring the player policy's preference for familiar continuations.
    # Under pressure retain more of the learned policy, even in a pawn
    # ending. Keep enough of the stricter cutoff to protect forced defenses.
    # Confidence and time pressure should change the preference between
    # playable moves more than they change the safety boundary.
    safety = ending * (1. - .55 * pressure)
    technique = safety * (1. - pressure * (1. - confidence))
    style = prior ** (.42 - .12 * pressure)
    style *= (strategic + .0001) ** (.40 + .34 * confidence)
    style = style ** (1. - technique) * prior ** (1.25 * technique)
    # Tempering the policy can overpromote its long tail. Keep speculative
    # alternatives when they offer a clear improvement or the choice is close.
    relative = prior / prior.max()
    marginal = (relative < .20) & (scores < scores.max() - .025)
    style[marginal] *= .55 + .45 * relative[marginal] / .20
    return sample_weights(style, scores, pressure, safety, technique)


def endgame_weight(board):
    """Phase depends on exchanges, independent of move number."""
    return np.clip((14 - board.occupied.bit_count()) / 6, 0., 1.)


def adjust_exchanges(board, moves, weights, scores, strategic):
    """Reward the natural take-back and avoid starting an optional exchange by habit."""
    if board.is_check():
        return weights
    last = board.peek() if board.move_stack else None
    took = False
    if last:
        before = board.copy(stack=1)
        before.pop()
        took = before.is_capture(last)
    best = scores.max()
    adjusted = weights.copy()
    quiet = any(w and score >= best - .04 and not board.is_capture(move)
                for w, score, move in zip(weights, scores, moves))
    for i, move in enumerate(moves):
        if not weights[i] or not board.is_capture(move) or move.promotion or board.gives_check(move):
            continue
        if took and move.to_square == last.to_square:
            if quiet and scores[i] >= best - .05:
                adjusted[i] *= 1.65
        elif scores[i] < best - .03 and strategic[i] < .45:
            adjusted[i] *= .58
        elif quiet and strategic[i] < .55 and weights[i] < .65:
            # Leave clear material wins alone even when a quiet move looks
            # just as good to the value network.
            from bullet_net import tactical_balance
            if tactical_balance(board, move) <= 0:
                adjusted[i] *= .65
    return adjusted / adjusted.sum()


def prefer_context(weights, scores, raw, ending):
    """Redistribute only the mass of close alternatives after tactical review."""
    close = (weights > 0) & (scores >= scores.max() - .04)
    if close.sum() < 2 or ending >= 1:
        return weights
    # Use the learned response before opening counts and hand-crafted tactics.
    # A floor bounds the odds change even for an unfamiliar move.
    style = weights[close] * (.025 + raw[close]) ** (.25 * (1. - ending))
    result = weights.copy()
    result[close] = style * (weights[close].sum() / style.sum())
    return result


def bullet_priorities(board, moves, weights, scores, seconds, pressure, raw):
    """Keep uncertainty among playable moves and simplify clear wins."""
    close = (weights > 0) & (scores >= scores.max() - .04)
    if close.sum() < 2:
        return weights
    result = weights.copy()
    # The short clock already narrows the shortlist. Ease concentration
    # gradually when there is no clear reply, leaving weaker moves alone.
    urgency = np.clip((12. - seconds) / 7., 0., 1.)
    choices = weights[close].copy()
    if raw is not None and urgency:
        # Use the learned response to the last turn as a fast second opinion.
        quick = raw[close] + .025
        mix = .30 * urgency * pressure
        choices = choices ** (1. - mix) * quick ** mix
    win = np.clip((scores.max() - .80) / .15, 0., 1.)
    if win:
        from bullet_net import tactical_balance
        for j, i in enumerate(np.flatnonzero(close)):
            move = moves[i]
            if (board.piece_type_at(move.to_square) in
                    (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
                    and tactical_balance(board, move) >= 0):
                choices[j] *= 1. + win * (.35 + .35 * urgency)
    result[close] = choices * (weights[close].sum() / choices.sum())
    return result


def blend_preferences(weights, scores, strategic, raw):
    """Rebalance reviewed choices using the player's position and recent moves."""
    if np.count_nonzero(weights) < 2 or not np.isfinite(scores).all():
        return weights
    # The reviewed shortlist already contains both policies. Temper its
    # exchange and confidence bonuses before blending in the original votes.
    gap = scores.max() - scores
    blend = weights ** .35 * (strategic + .0001) ** .65
    blend *= (raw + .025) ** .08 * np.exp(-3. * gap)
    blend /= blend.sum()
    # A different plan needs corroboration. When recent play favors the
    # current choice, avoid switching to a lower-rated continuation on
    # the strength of the position policy alone.
    old, new = weights.argmax(), blend.argmax()
    if old != new and scores[new] < scores[old] and raw[new] < raw[old]:
        return weights
    # Limit changes for speculative moves. Transfer any excess from weak
    # candidates to the rest without increasing their share after normalization.
    blend = np.clip(blend, .5 * weights, 1.8 * weights)
    blend /= blend.sum()
    weak = gap > .08
    blend[weak] = np.minimum(blend[weak], weights[weak])
    remaining = blend[~weak].sum()
    if remaining == 0:
        return weights
    blend[~weak] *= (1. - blend[weak].sum()) / remaining
    # Keep half the original distribution so split votes retain variety.
    return .5 * (weights + blend)


def review_alternatives(weights, scores, preparing):
    """Preserve near ties and distinguish a sole defense from a routine choice."""
    if not np.isfinite(scores).all():
        return weights
    gap = scores.max() - scores
    # Match the tolerance used for learned preferences. A second viable
    # option means we can leave the ordinary sampler in charge.
    close = gap <= .04
    if preparing:
        # Never turn a weakly supported resource into a confident preview
        # simply by discarding the alternatives. Defer to the real turn.
        if weights[close].sum() < .5:
            return np.zeros_like(weights)
        return np.where(close, weights, 0.)
    if close.sum() != 1:
        return weights
    separation = np.partition(gap, 1)[1]
    strength = np.clip((separation - .04) / .08, 0., 1.)
    return weights * np.where(close, 1., 1. - .8 * strength)


def include_repertoire(board, moves, selected, counts):
    """Give recurring opening lines a chance to pass the normal review."""
    extra = [i for i, move in enumerate(moves)
             if i not in selected and counts.get(move.uci(), 0) >= 5]
    extra.sort(key=lambda i: -counts[moves[i].uci()])
    for i in extra[:3]:
        if not allows_mate(board, moves[i]):
            selected.append(i)


def include_follow_up(board, moves, selected, prior, instinct):
    """Keep one playable continuation when the fast shortlist would omit it."""
    if len(board.move_stack) < 2 or len(selected) != 2:
        return
    previous = board.move_stack[-2]
    # The last piece may have been captured. A move back under attack can
    # still be a legitimate retreat, unlike an unforced change of mind.
    if board.color_at(previous.to_square) != board.turn:
        return
    from bullet_net import tactical_balance
    for i in np.argsort(-prior):
        if prior[i] < .1 * prior[selected[0]]:
            break
        move = moves[i]
        if i in selected or move.from_square != previous.to_square or instinct[i] < .04:
            continue
        if (not quiet_return(board, move) and not allows_mate(board, move)
                and tactical_balance(board, move) >= 0):
            selected.append(i)
            return


def allows_pawn_chase(board, move):
    """Can a supported pawn reach the sixth or seventh rank with tempo?"""
    side = board.turn
    board.push(move)
    try:
        pawns = board.pawns & board.occupied_co[not side]
        queens = board.queens & board.occupied_co[side]
        advanced = (chess.BB_RANK_3 | chess.BB_RANK_4 if side
                    else chess.BB_RANK_5 | chess.BB_RANK_6)
        for src in chess.scan_forward(pawns & advanced):
            dest = src + (-8 if side else 8)
            attacks = chess.BB_PAWN_ATTACKS[not side][dest]
            if (attacks & queens and chess.BB_PAWN_ATTACKS[side][dest] & pawns
                    and board.is_legal(chess.Move(src, dest))):
                return True
        return False
    finally:
        board.pop()


def rook_traps_queen(board, move):
    """Test quiet rook attacks after a queen grabs a pawn deep in enemy territory."""
    from bullet_net import tactical_balance
    target = move.to_square
    if (board.piece_type_at(move.from_square) != chess.QUEEN
            or board.piece_type_at(target) != chess.PAWN
            or chess.square_rank(target if board.turn else chess.square_mirror(target)) < 5
            or board.gives_check(move)):
        return False
    after = board.copy(stack=False)
    after.push(move)
    rooks = after.rooks & after.occupied_co[after.turn]
    lines = chess.BB_FILES[chess.square_file(target)] | chess.BB_RANKS[chess.square_rank(target)]
    for attack in after.generate_legal_moves(from_mask=rooks, to_mask=lines & ~after.occupied):
        after.push(attack)
        try:
            if not after.attacks_mask(attack.to_square) & chess.BB_SQUARES[target]:
                continue
            # A countercheck or capture elsewhere can also rescue the position.
            # Only flag a trap if even the best reply loses at least a piece
            # after accounting for the pawn already won.
            replies = list(after.legal_moves)
            replies.sort(key=lambda m: m.from_square != target)
            if replies and all(tactical_balance(after, m) <= -4 for m in replies):
                return True
        finally:
            after.pop()
    return False


def best_escape(board, moves, weights, scores, instinct):
    from bullet_net import tactical_balance
    i = instinct.argmax()
    if (instinct[i] < .9 or not weights[i] or scores[i] < scores.max() - .08
            or scores.max() >= .15):
        return False
    attacked = board.attacks_mask(board.peek().to_square) & board.occupied_co[board.turn]
    return (bool(attacked & (board.queens | board.rooks))
            and tactical_balance(board, moves[i]) >= 0)


def follow_through(board, moves, weights, scores, instinct, preparing, plans=None):
    """Keep sound opening plans and respect credible material warnings."""
    from bullet_net import tactical_balance
    if not np.isfinite(scores).all():
        return weights
    result = weights.copy()
    close = scores >= scores.max() - .04
    if plans is None:
        plans = intentions(board)
    for i, move in enumerate(moves):
        if (move in plans and close[i] and instinct[i] >= .04 and result[i]
                and tactical_balance(board, move) >= 0):
            result[i] *= np.exp(.2)  # log-odds fitted by fit_bullet_plans.py
    enemy = board.occupied_co[not board.turn]
    ranks = (chess.BB_RANK_3 | chess.BB_RANK_4 if board.turn
             else chess.BB_RANK_5 | chess.BB_RANK_6)
    if (board.queens & ~enemy and (board.pawns & enemy & ranks).bit_count() >= 2
            and not board.is_check()):
        chase = np.array([allows_pawn_chase(board, m) for m in moves])
        if chase.any() and np.any(~chase & close & (instinct >= .05) & (weights > 0)):
            for i in np.flatnonzero(chase):
                if not board.is_capture(moves[i]) and not board.gives_check(moves[i]):
                    result[i] *= .25
    # The second network can restore moves discarded by the tactical policy.
    # Only discount a material loss with a credible, comparable escape.
    suspect = [i for i, move in enumerate(moves)
               if weights[i] and instinct[i] < .01 and not board.gives_check(move)
               and not move.promotion and tactical_balance(board, move) <= -3]
    if suspect and any(close[i] and weights[i] and instinct[i] >= .1
                       and tactical_balance(board, move) >= 0 for i, move in enumerate(moves)):
        result[suspect] *= 0. if preparing else .15
    # WDL differences near a lost position can be smaller than the review
    # tolerance even when the last move forks heavy pieces. Restore the
    # tactical vote only for a safe, supported response to that attack.
    if board.move_stack and best_escape(board, moves, result, scores, instinct):
        escape = instinct.argmax()
        for i, move in enumerate(moves):
            if (i != escape and result[i] and not board.gives_check(move)
                    and not move.promotion and tactical_balance(board, move) <= -2):
                result[i] *= 1. - instinct[escape]
    if not preparing and board.ply() >= 16:
        trapped = [i for i, move in enumerate(moves)
                   if result[i] and rook_traps_queen(board, move)]
        if trapped and any(i not in trapped and result[i] and close[i]
                           and tactical_balance(board, m) >= 0 for i, m in enumerate(moves)):
            result[trapped] *= .05
    return result / result.sum()


def heavy_against_pawn(board):
    side = board.turn
    return (board.occupied.bit_count() == 4 and bool(board.pawns & board.occupied_co[not side])
            and bool((board.rooks | board.queens) & board.occupied_co[side]))


def last_pawn(history, moves, instinct):
    """Convert rook or queen versus one pawn without giving away the win."""
    board = history.board
    enemy = board.occupied_co[not board.turn]
    if (enemy.bit_count() != 2 or not enemy & board.pawns
            or not (board.rooks | board.queens) & ~enemy):
        return None
    conversions = []
    for i, move in enumerate(moves):
        if not board.is_capture(move):
            continue
        after = child(history, move).board
        if not after.is_stalemate() and not any(after.generate_legal_captures()):
            conversions.append(i)
    if not conversions:
        return None
    result = np.zeros_like(instinct)
    result[conversions] = instinct[conversions] + 1e-8
    return result / result.sum()


def avoid_rook_loop(history, moves, weights):
    """Avoid shuffling against a distant pawn when a safe alternative exists."""
    board = history.board
    if not heavy_against_pawn(board):
        return weights
    # Repetition may be the best defense against imminent promotion.
    advanced = (chess.BB_RANK_2 | chess.BB_RANK_3 if board.turn
                else chess.BB_RANK_6 | chess.BB_RANK_7)
    if board.pawns & advanced:
        return weights
    safe = np.zeros_like(weights)
    for i in np.flatnonzero(weights):
        branch = child(history, moves[i])
        b = branch.board
        if (branch.seen[b._transposition_key()] == 1 and not b.is_stalemate()
                and not any(b.generate_legal_captures())):
            safe[i] = weights[i]
    return safe / safe.sum() if safe.any() else weights


def promotion_defense(board, moves, weights, scores):
    """Check imminent promotions and tempo checks against apparent blockades."""
    from bullet_net import material_gain, tactical_balance
    rank = chess.BB_RANK_2 if board.turn else chess.BB_RANK_7
    if not rank & board.pawns & board.occupied_co[not board.turn] or np.count_nonzero(weights) < 2:
        return weights
    exposed, safe = [], []
    for i in np.flatnonzero(weights):
        move = moves[i]
        balance = tactical_balance(board, move)  # includes all promotion types and captures
        gain = material_gain(board, move)
        board.push(move)
        try:
            # A rook in front of the pawn may be forked with check. A
            # material-only reply list misses noncapturing checks like Nd7+.
            checks = (m for m in board.legal_moves if not m.promotion
                      and not board.is_capture(m) and board.gives_check(m))
            complete = True
            for n, reply in enumerate(checks):
                if n == 3:
                    complete = False
                    break
                balance = min(balance, gain - tactical_balance(board, reply))
                if balance <= -3:
                    break
            if balance <= -3:
                exposed.append(i)
            elif complete and balance >= -1:
                safe.append(i)
        finally:
            board.pop()
    result = weights.copy()
    for i in exposed:
        # Keep counterplay when the only alternative is clearly worse.
        if any(scores[j] >= scores[i] - .04 for j in safe):
            result[i] = 0.
    return result * (weights.sum() / result.sum())


def review(bot, history, moves, instinct, seconds, familiar, raw=None, *, preparing=False, toby=None):
    board = history.board
    if len(moves) == 1 or supported(board) or board.occupied_co[not board.turn].bit_count() == 1:
        return instinct
    # The tactical policy already finds all immediate mates. Do not dilute them.
    first = moves[instinct.argmax()]
    if board.gives_check(first) and child(history, first).board.is_checkmate():
        return instinct
    middle = board.ply() >= 16 and board.occupied.bit_count() > 12
    mate = forcing_mates(board, moves, instinct, fast=seconds <= 1 or preparing)
    if mate is not None:
        if preparing or not middle or raw is None or board.is_check() or seconds >= 15:
            return mate
        # The first two ideas in either policy get full attention. For
        # less obvious checks, each extra candidate makes it less likely
        # that the player calculates this line before committing.
        rank = min(np.count_nonzero(policy > policy[mate > 0].max())
                   for policy in (instinct, raw))
        if rank < 2:
            return mate
        attention = (1. - .22 * (1. - max(0., seconds) / 15.)) ** (rank - 1)
    ordinary = _review_candidates(bot, history, moves, instinct, seconds, familiar, raw,
                                  preparing=preparing, middle=middle, toby=toby)
    if mate is None:
        # Toby 2.1 Bullet draw temperature. Keep the tactical exclusions
        # and leave prepared replies, evasions and conversions alone.
        if (middle and not preparing and not board.is_check() and raw is not None
                and np.count_nonzero(ordinary) > 1):
            softened = ordinary ** (1 / 1.2)
            return softened / softened.sum()
        return ordinary
    return attention * mate + (1. - attention) * ordinary


def widen_bullet_review(board, moves, selected, strategic, raw, instinct):
    """Cover likely short-clock choices without spending a full search on every move."""
    from bullet_net import tactical_balance

    # Rounded log-policy coefficients fitted to Toby 2.1 network predictions.
    vote = (strategic + .0001) ** .92 * (raw + .0001) ** .01 * (instinct + .01) ** .03
    vote /= vote.sum()
    covered = vote[selected].sum()
    for i in np.argsort(-vote):
        if len(selected) >= 5 or covered >= .85 or vote[i] < .035:
            break
        if i in selected:
            continue
        move = moves[i]
        if (move.promotion or quiet_return(board, move) or allows_mate(board, move)
                or tactical_balance(board, move) < 0):
            continue
        selected.append(i)
        covered += vote[i]


def _review_candidates(bot, history, moves, instinct, seconds, familiar, raw, *, preparing, middle, toby=None):
    board = history.board
    conversion = last_pawn(history, moves, instinct)
    if conversion is not None:
        return conversion
    if seconds <= 1:
        return avoid_rook_loop(history, moves, instinct)

    # Both policies score all legal moves. Give resources missed by the small
    # network a path back in, even if its shortlist assigned them zero mass.
    candidates, player, _ = bot.policy(history)
    by_move = dict(zip(candidates, player))
    strategic = np.array([by_move[m] for m in moves])
    prediction = toby.result(moves) if toby is not None and middle and not preparing else None
    if prediction is not None and raw is not None:
        # Use the network's full legal distribution before shortlisting.
        # Retain Caruana context and apply temperature only at the final draw.
        predicted = np.asarray(prediction)
        strategic = .65 * predicted + .35 * strategic
        raw = .65 * predicted + .35 * raw
    if familiar:
        prior = .55 * instinct + .45 * strategic
    else:
        prior = (strategic + .0001) ** .86 * (.04 + instinct) ** .32
    limit = 2 if seconds <= 10 else 5
    selected = []
    for i in np.argsort(-prior):
        if not allows_mate(board, moves[i]):
            selected.append(i)
        if len(selected) == limit:
            break
    # An ambiguous middlegame often splits the two policies. Spend one
    # extra value slot on the best omitted position-policy move. Keep all
    # tactical checks and the fast and preview budgets unchanged.
    if (middle and not preparing and seconds > 10 and not board.is_check()
            and len(selected) == limit and strategic.max() < .60):
        extra = next((i for i in np.argsort(-strategic) if i not in selected), None)
        if extra is not None and strategic[extra] >= .015 and not allows_mate(board, moves[extra]):
            selected.append(extra)
    if seconds <= 10 and not preparing:
        include_follow_up(board, moves, selected, prior, instinct)
    if familiar and seconds > 10:
        key = ' '.join(board.fen().split()[:4])
        include_repertoire(board, moves, selected, bot.bullet_net.continuations[key])
    if not selected:
        return instinct
    plans = intentions(board) if seconds > 3 else set()
    # Allow one credible preparation to reach review, even on a short clock.
    for i in np.argsort(-prior):
        if moves[i] in plans and instinct[i] >= .04:
            if i not in selected and not allows_mate(board, moves[i]):
                selected.append(i)
            break
    weights = prior[selected].copy()
    for j, i in enumerate(selected):
        if quiet_return(board, moves[i]):
            weights[j] *= .35
    if (seconds > 3 and len(selected) > 1 and not (familiar and board.ply() < 6)
            and weights[0] < .97 * weights.sum()):
        if middle and not preparing and raw is not None and not board.is_check():
            extra = omitted_idea(board, moves, selected, raw, plans)
            if extra is not None:
                selected.append(extra)
            if seconds <= 10:
                widen_bullet_review(board, moves, selected, strategic, raw, instinct)
            weights = np.concatenate((weights, prior[selected[len(weights):]]))
        moves_to_check = [moves[i] for i in selected]
        scores = evaluate(bot, history, moves_to_check, deep=seconds > 15 and not familiar)
        pressure = decision_pressure(board, strategic, instinct, seconds)
        confidence = np.clip((strategic.max() - .65) / .25, 0., 1.)
        # Long tactical middlegames can last well past move 50.
        ending = endgame_weight(board)
        weights = player_weights(weights, scores, pressure, confidence, strategic[selected], ending)
        weights = adjust_exchanges(board, moves_to_check, weights, scores, strategic[selected])
        if raw is not None and not familiar:
            # In middlegames the shortlist and blend already use both
            # policies. Avoid sharpening close choices then softening again.
            if not middle or preparing:
                weights = prefer_context(weights, scores, raw[selected], ending)
            if not preparing and board.ply() >= 16 and seconds > 10:
                weights = blend_preferences(weights, scores, strategic[selected], raw[selected])
        if not preparing and board.ply() >= 16:
            weights = bullet_priorities(board, moves_to_check, weights, scores, seconds, pressure,
                                         raw[selected] if raw is not None else None)
        if not preparing:
            # Keep checks and material warnings outside the position vote.
            # Repetition, plans and all final tactical vetoes still act last.
            if middle and seconds > 10:
                weights = quiet_preferences(board, moves_to_check, weights, scores,
                                            strategic[selected], seconds=seconds, plans=plans,
                                            raw=raw[selected] if raw is not None else None)
            weights = practical_choices(history, moves_to_check, weights, scores, instinct[selected])
            weights = review_alternatives(weights, scores, False)
            if middle and raw is not None:
                weights = first_impression(board, moves_to_check, weights, scores, strategic[selected],
                                           raw[selected], plans, pressure)
        weights = follow_through(board, moves_to_check, weights, scores, instinct[selected], preparing, plans)
        if preparing:
            weights = review_alternatives(weights, scores, True)
        weights = guard_queen(board, moves_to_check, weights, scores, instinct[selected])
        if not weights.any():
            return np.zeros_like(instinct)
        weights = promotion_defense(board, moves_to_check, weights, scores)
    result = np.zeros_like(instinct)
    result[selected] = weights / weights.sum()
    return avoid_rook_loop(history, moves, result)


def prepared_choice(choices, weights):
    """Do not sample a runner-up before the actual turn."""
    if not len(choices) or not np.isfinite(weights).all():
        return None
    first = int(weights.argmax())
    return choices[first] if weights[first] >= .62 else None


def preparation_reason(before, after, trigger, move, probability, reviewed, instinct, familiar):
    """Require a concrete reason and independent support for speculative replies."""
    from bullet_net import tactical_balance

    if not after.is_legal(move) or allows_mate(after, move):
        return None
    if after.legal_moves.count() == 1:
        return "forced"
    if after.gives_check(move):
        result = after.copy(stack=False)
        result.push(move)
        if result.is_checkmate():
            return "mate"
    # A narrow review can normalize a weak move to 100%. Require support
    # from the tactical policy before narrowing, even on a checking move.
    if instinct < .45 or tactical_balance(after, move) < 0:
        return None
    if before.is_capture(trigger) and after.is_capture(move) and move.to_square == trigger.to_square:
        # Choosing which piece to take back with can decide the structure.
        # Leave that decision to the live policies beyond the opening.
        if after.ply() >= 16:
            takes = list(after.generate_legal_captures(to_mask=chess.BB_SQUARES[trigger.to_square]))
            if len(takes) != 1 or reviewed < .75 or instinct < .60:
                return None
        return "recapture"
    if probability < .12 or reviewed < .75 or instinct < .60:
        return None
    if after.is_check():
        return "evasion"
    if familiar:
        return "book"
    if (after.is_attacked_by(not after.turn, move.from_square)
            and not before.is_attacked_by(not after.turn, move.from_square)
            and not quiet_return(after, move) and reviewed >= .85):
        return "defense"
    return None


def exact_reply(board, moves):
    """Only prepare a clear conversion or a necessary drawing defense."""
    side = bool(board.occupied_co[chess.WHITE] & ~board.kings)
    winning = bool(distance(board, side))
    if (board.turn == side) != winning:
        # Don't guess how to press a theoretical draw or resist a loss.
        return None
    best = technique(board, moves, np.ones(len(moves)))
    candidates = [moves[i] for i in np.flatnonzero(best)]
    if not winning:
        # A free capture guarantees the draw even if other escapes exist.
        for move in candidates:
            if board.is_capture(move):
                return move, "defense"
        return (candidates[0], "defense") if len(candidates) == 1 else None
    # Prefer the normal promotion if both it and a rook win. A stalemating
    # queen has already been excluded by technique.
    for piece in (chess.QUEEN, chess.ROOK):
        for move in candidates:
            if move.promotion == piece:
                return move, "promotion"
    if len(candidates) == 1:
        return candidates[0], "conversion"
    return None


def ending_reply(board):
    """Short-circuit unambiguous endings before speculative neural review."""
    moves = list(board.legal_moves)
    if len(moves) == 1:
        return moves[0], "forced"
    after = board.copy(stack=False)
    for move in moves:
        if not board.gives_check(move):
            continue
        after.push(move)
        if after.is_checkmate():
            return move, "mate"
        after.pop()
    if supported(board):
        return exact_reply(board, moves)
    if board.occupied == board.kings | board.pawns:
        # In a race wait for the real turn if either side can promote
        # immediately after us, or if the new queen could be taken.
        queens = [move for move in moves if move.promotion == chess.QUEEN]
        if len(queens) == 1:
            return queens[0], "promotion"
    if board.occupied.bit_count() == 4:
        # Only simplify when the piece left over belongs to us and wins.
        for move in board.generate_legal_captures():
            after.push(move)
            if (supported(after) and after.occupied_co[board.turn].bit_count() == 2
                    and distance(after, board.turn)):
                return move, "conversion"
            after.pop()
    return None


def safe_ending_reply(branch, move):
    """Don't commit across a draw boundary or leave a free promotion."""
    board = branch.board
    result = board.copy(stack=False)
    result.push(move)
    if result.is_checkmate():
        return True
    if (result.is_stalemate() or result.halfmove_clock >= 99
            or branch.seen.get(result._transposition_key(), 0) >= 2):
        return False
    if move.promotion and any(m.to_square == move.to_square for m in result.legal_moves):
        return False
    if supported(result) and result.occupied_co[board.turn].bit_count() == 2:
        # Depth counts full moves including a one-unit terminal offset.
        # Decline if a draw claim could arrive before mate or promotion.
        depth = distance(result, board.turn)
        if not depth or result.halfmove_clock + 2 * (depth - 1) > 100:
            return False
    if supported(board):
        return True
    if supported(result):
        side = bool(result.occupied_co[chess.WHITE] & ~result.kings)
        return bool(distance(result, side)) == (side == board.turn)
    return not any(m.promotion for m in result.legal_moves) and not allows_mate(board, move)


def anticipate(before, trigger, after, move, reason, *, continuation=False):
    """Prepare a concrete intention, not a solution to a hypothetical position."""
    if reason == "recapture":
        return before.is_capture(trigger) and after.is_capture(move) and move.to_square == trigger.to_square
    if reason == "forced":
        return True
    if reason == "book":
        return not continuation
    if reason == "promotion":
        # A nonstandard promotion usually needs a fresh look at the king.
        return move.promotion == chess.QUEEN or before.legal_moves.count() == 1
    if reason in ("defense", "conversion"):
        # In particular don't queue exact king opposition or a distant
        # rook/queen maneuver just because the table favors it.
        if after.is_capture(move):
            return not continuation or move.to_square == trigger.to_square
        if continuation or reason != "conversion":
            return False
        # A simple push or king approach is plausible only when the same
        # move works against multiple replies (checked after collecting).
        piece = after.piece_type_at(move.from_square)
        king = after.king(not after.turn)
        return piece == chess.PAWN or (piece == chess.KING and
                chess.square_distance(king, move.to_square) < chess.square_distance(king, move.from_square))
    if reason == "mate":
        return before.legal_moves.count() == 1 or (not continuation and before.is_check())
    return False


def plan_replies(bot, history, *, should_yield=None):
    """Precompute only clear, trigger-specific replies without touching game RNG."""
    moves, likelihood, _ = bot.policy(history)
    # Estimate opening replies from games where Caruana faced them, not
    # just from what he himself tends to play on the other side.
    if history.board.ply() < 16 and history.board.occupied.bit_count() > 7:
        counts = []
        for move in moves:
            after = child(history, move).board
            counts.append(sum(bot.book.get(' '.join(after.fen().split()[:4]), {}).values()))
        likelihood = (np.array(counts) + 24 * likelihood) / (sum(counts) + 24)
    plans = []
    for i in np.argsort(-likelihood)[:3]:
        if (should_yield and should_yield()) or likelihood[i] < .07:
            break
        branch = child(history, moves[i], stack=12)
        board = branch.board
        if board.is_game_over() or branch.seen[board._transposition_key()] >= 3:
            continue
        ending = board.occupied.bit_count() <= 7
        if ending:
            if board.halfmove_clock >= 100:
                continue
            reply = ending_reply(board)
            if reply:
                response, reason = reply
                if (anticipate(history.board, moves[i], board, response, reason)
                        and safe_ending_reply(branch, response)):
                    plans.append(dict(trigger=moves[i].uci(), move=response.uci(), reason=reason))
                continue
            if supported(board):
                continue
        if (board.ply() >= 16 and not history.board.is_capture(moves[i])
                and board.legal_moves.count() > 1):
            continue
        key = ' '.join(board.fen().split()[:4])
        # Speculation uses an estimated clock. Keep the bounded v19 review
        # and save the richer context and follow-up for a confirmed turn.
        remaining = bot.estimated_remaining(board.ply())
        choices, instinct, raw = bot.bullet_net.policy(board, remaining, include_raw=True, preparing=True)
        familiar = board.ply() < 16 and key in bot.bullet_net.continuations
        if should_yield and should_yield():
            break
        weights = review(bot, branch, choices, instinct, np.clip(remaining * 60, 4., 15.), familiar, raw, preparing=True)
        response = prepared_choice(choices, weights)
        if response is None:
            continue
        j = choices.index(response)
        reason = preparation_reason(history.board, board, moves[i], response, likelihood[i],
                                    weights[j], instinct[j], familiar)
        if (reason and anticipate(history.board, moves[i], board, response, reason)
                and (not ending or safe_ending_reply(branch, response))):
            plans.append(dict(trigger=moves[i].uci(), move=response.uci(), reason=reason))
    # Several likely triggers may support the same plan. Don't offer a
    # menu of unrelated instant answers before seeing the opponent's move.
    for plan in plans:
        same = [line for line in plans if line["move"] == plan["move"]]
        if plan["reason"] == "conversion" and len(same) == 1:
            after = history.board.copy(stack=False)
            after.push_uci(plan["trigger"])
            if not after.is_capture(chess.Move.from_uci(plan["move"])):
                continue
        return same
    return []


def extend_replies(history, lines, depth, should_yield=None):
    """Expand verified replies breadth first, without recursive neural inference."""
    from collections import deque
    from bullet_net import tactical_balance

    def advance(root, line):
        branch = child(root, chess.Move.from_uci(line["trigger"]), stack=12)
        return child(branch, chess.Move.from_uci(line["move"]), stack=12)

    def done(h):
        b = h.board
        return (b.halfmove_clock >= 99 or h.seen[b._transposition_key()] >= 3
                or b.is_game_over())

    if depth <= 1:
        return
    work = deque((advance(history, line), line, 1) for line in lines)
    budget = 24
    while work and budget:
        root, parent, level = work.popleft()
        if should_yield and should_yield():
            return
        if done(root):
            continue
        board = root.board
        triggers = list(board.legal_moves)
        # In crowded positions examine only checks and direct exchanges
        # involving the piece that just moved.
        target = board.peek().to_square
        if board.occupied.bit_count() > 7:
            triggers = [m for m in triggers if m.to_square == target or board.gives_check(m)]
        else:
            triggers.sort(key=lambda m: (not board.is_capture(m), not board.gives_check(m),
                                         chess.square_distance(m.to_square, board.king(not board.turn))))
        follow = []
        for trigger in triggers[:8]:
            if not budget or len(follow) == 3:
                break
            if should_yield and should_yield():
                return
            budget -= 1
            branch = child(root, trigger, stack=12)
            if done(branch):
                continue
            b = branch.board
            if b.occupied.bit_count() <= 7:
                reply = ending_reply(b)
            elif b.legal_moves.count() == 1:
                reply = next(iter(b.legal_moves)), "forced"
            elif trigger.to_square == target and board.is_capture(trigger):
                takes = list(b.generate_legal_captures(to_mask=chess.BB_SQUARES[target]))
                if len(takes) != 1 or takes[0].promotion or tactical_balance(b, takes[0]) <= 0:
                    continue
                reply = takes[0], "recapture"
            else:
                continue
            if not reply:
                continue
            move, reason = reply
            if (not anticipate(board, trigger, b, move, reason, continuation=True)
                    or not safe_ending_reply(branch, move)):
                continue
            if follow and move.uci() != follow[0]["move"]:
                continue
            line = dict(trigger=trigger.uci(), move=move.uci(), reason=reason)
            follow.append(line)
            if level + 1 < min(depth, 3) and reason in ("forced", "recapture", "promotion"):
                work.append((child(branch, move, stack=12), line, level + 1))
        if follow:
            parent["next"] = follow
