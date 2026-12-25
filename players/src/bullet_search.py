"""Small, batched lookahead using the two bundled Caruana networks."""
from copy import copy

import numpy as np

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
    """Compare moves from our side, then check the likely reply to close leaders."""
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
    for i in sorted(parents, key=lambda i: -scores[i])[:2]:
        if scores[i] < scores.max() - .09:
            break
        branch = branches[i]
        replies, indices = legal_indices(branch.board, bot.cfg['king_takes_rook'])
        reply = replies[np.argmax(logits[i, indices])]
        continuations.append((i, child(branch, reply)))
    if continuations:
        replies, _ = predict(bot.net, [branch for _, branch in continuations])
        for (i, branch), value in zip(continuations, replies):
            board = branch.board
            if board.is_checkmate():
                scores[i] = 0.
            else:
                if board.is_game_over() or branch.seen[board._transposition_key()] >= 3:
                    value = .5
                # A plausible refutation matters more than a cooperative reply.
                scores[i] += (.65 if value < scores[i] else .2) * (value - scores[i])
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
    return sample_weights(style, scores, pressure, safety, technique)


def endgame_weight(board):
    """Phase depends on exchanges, independent of move number."""
    return np.clip((14 - board.occupied.bit_count()) / 6, 0., 1.)


def review(bot, history, moves, instinct, seconds, familiar):
    board = history.board
    if len(moves) == 1 or board.occupied_co[not board.turn].bit_count() == 1:
        return instinct
    # The tactical policy already finds all immediate mates. Do not dilute them.
    first = moves[instinct.argmax()]
    if board.gives_check(first) and child(history, first).board.is_checkmate():
        return instinct
    if seconds <= 1:
        return instinct

    # Both policies score all legal moves. Give resources missed by the small
    # network a path back in, even if its shortlist assigned them zero mass.
    candidates, player, _ = bot.policy(history)
    by_move = dict(zip(candidates, player))
    strategic = np.array([by_move[m] for m in moves])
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
    if not selected:
        return instinct
    weights = prior[selected].copy()
    for j, i in enumerate(selected):
        if quiet_return(board, moves[i]):
            weights[j] *= .35
    if (seconds > 3 and len(selected) > 1 and not (familiar and board.ply() < 6)
            and weights[0] < .97 * weights.sum()):
        moves_to_check = [moves[i] for i in selected]
        scores = evaluate(bot, history, moves_to_check, deep=seconds > 15 and not familiar)
        pressure = decision_pressure(board, strategic, instinct, seconds)
        confidence = np.clip((strategic.max() - .65) / .25, 0., 1.)
        # Long tactical middlegames can last well past move 50.
        ending = endgame_weight(board)
        weights = player_weights(weights, scores, pressure, confidence, strategic[selected], ending)
    result = np.zeros_like(instinct)
    result[selected] = weights / weights.sum()
    return result

def plan_replies(bot, history):
    """Prepare conditional arrows without consuming the game's random draws."""
    moves, likelihood, _ = bot.policy(history)
    # Estimate opening replies from games where Caruana faced them, not
    # just from what he himself tends to play on the other side.
    if history.board.ply() < 16:
        counts = []
        for move in moves:
            after = child(history, move).board
            counts.append(sum(bot.book.get(' '.join(after.fen().split()[:4]), {}).values()))
        likelihood = (np.array(counts) + 24 * likelihood) / (sum(counts) + 24)
    plans = []
    for i in np.argsort(-likelihood)[:3]:
        if likelihood[i] < .07:
            break
        branch = child(history, moves[i], stack=6)
        board = branch.board
        if board.is_game_over() or branch.seen[board._transposition_key()] >= 3:
            continue
        key = ' '.join(board.fen().split()[:4])
        archive = bot.book.get(key, {})
        if sum(archive.values()) >= 8:
            response = max(archive, key=archive.get)
            move = next((m for m in board.legal_moves if m.uci() == response), None)
            if move and archive[response] >= .55 * sum(archive.values()) and not allows_mate(board, move):
                plans.append(dict(trigger=moves[i].uci(), move=response))
                continue
        remaining = bot.estimated_remaining(board.ply())
        choices, instinct = bot.bullet_net.policy(board, remaining)
        familiar = board.ply() < 16 and key in bot.bullet_net.continuations
        weights = review(bot, branch, choices, instinct, np.clip(remaining * 60, 4., 15.), familiar)
        best = int(weights.argmax())
        # Leave ambiguous positions to the usual move request. A recapture
        # can still be poisoned, even when it is the only obvious move.
        if weights[best] < .50 or allows_mate(board, choices[best]):
            continue
        plans.append(dict(trigger=moves[i].uci(), move=choices[best].uci()))
    return plans
