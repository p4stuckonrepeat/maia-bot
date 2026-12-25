"""Small, batched lookahead using the two bundled Caruana networks."""
from copy import copy

import numpy as np

from encoding import legal_indices, planes
from practice_rules import allows_mate, quiet_return


def child(history, move):
    branch = copy(history)
    branch.board = history.board.copy(stack=False)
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


def sample_weights(prior, scores):
    """Keep the player's preferences for close alternatives, penalize clear losses."""
    if not np.isfinite(scores).all():
        return prior / prior.sum()
    gap = scores.max() - scores
    weights = prior * np.exp(-48 * np.maximum(0., gap - .012))
    weights[gap > .085] = 0.
    return weights / weights.sum()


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
        weights = sample_weights(weights, scores)
    result = np.zeros_like(instinct)
    result[selected] = weights / weights.sum()
    return result
