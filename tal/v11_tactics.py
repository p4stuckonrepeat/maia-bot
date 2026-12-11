"""Small legal tactical proofs, without an external engine or material bonuses."""
from dataclasses import dataclass
import time

import chess


class ProofBudget(Exception):
    pass


@dataclass
class Budget:
    nodes: int
    seconds: float

    def __post_init__(self):
        self.visited = 0
        self.deadline = time.monotonic()+self.seconds

    def step(self):
        if self.visited >= self.nodes or time.monotonic() >= self.deadline:
            raise ProofBudget()
        self.visited += 1


def pushed(board, move):
    child = board.copy(stack=True)
    child.push(move)
    return child


def mate_one(board, budget):
    if board.is_game_over(claim_draw=False):
        return None
    for move in board.legal_moves:
        budget.step()
        if board.gives_check(move) and pushed(board, move).is_checkmate():
            return move.uci()
    return None


def mate_two_after(child, budget):
    """All defender replies must permit mate; an optional draw escapes proof."""
    if child.is_game_over(claim_draw=False) or child.can_claim_draw():
        return None
    branches = []
    for reply in child.legal_moves:
        budget.step()
        after = pushed(child, reply)
        continuation = mate_one(after, budget)
        if continuation is None:
            return None
        branches.append({'opponent': reply.uci(), 'mate': continuation})
    return branches or None


def forced_mate_two(board, budget):
    """Find a checking mate-in-two threat, retaining every legal defense."""
    if board.is_game_over(claim_draw=False):
        return None
    for attack in board.legal_moves:
        budget.step()
        if not board.gives_check(attack):
            continue
        child = pushed(board, attack)
        if child.is_checkmate():
            return {'first': attack.uci(), 'defenses': [], 'attacking_moves': 1}
        branches = mate_two_after(child, budget)
        if branches is not None:
            return {'first': attack.uci(), 'defenses': branches, 'attacking_moves': 2}
    return None


LIMITS = {'bullet': (96, .006, 2), 'blitz': (256, .015, 3),
          'rapid': (768, .035, 4), 'classical': (1536, .060, 5)}


def guard(board, probabilities, mode):
    nodes, seconds, count = LIMITS[mode]
    budget = Budget(nodes, seconds)
    roots = sorted(probabilities, key=lambda u: (-probabilities[u], u))[:count]
    refuted, long_refuted, wins, stopped = {}, {}, {}, False
    checked = []
    try:
        # Refutation checks run first so the proof budget does not get spent
        # on an attractive attack while overlooking immediate counter-mate.
        for u in roots:
            move = chess.Move.from_uci(u)
            child = pushed(board, move)
            if child.is_checkmate():
                wins[u] = []
                continue
            reply = mate_one(child, budget)
            checked.append(u)
            if reply is not None:
                refuted[u] = reply
        # Bullet has no neural continuation search. A concrete checking mate
        # can still be proved cheaply, so spend the remaining SAME node/time
        # allowance on it in every mode. Finish immediate refutations first;
        # never trade that coverage for an incomplete longer proof.
        for u in roots:
            if u in refuted or u in wins:
                continue
            threat = forced_mate_two(pushed(board, chess.Move.from_uci(u)), budget)
            if threat is not None:
                long_refuted[u] = threat
        for u in roots:
            if u in refuted or u in long_refuted or u in wins:
                continue
            move = chess.Move.from_uci(u)
            if board.gives_check(move):
                branches = mate_two_after(pushed(board, move), budget)
                if branches is not None:
                    wins[u] = branches
    except ProofBudget:
        stopped = True
    out = dict(probabilities)
    if wins:
        selected = min(wins, key=lambda u: (-probabilities[u], u))
        out = {u: float(u == selected) for u in out}
    elif refuted or long_refuted:
        excluded = set(refuted) | set(long_refuted)
        total = sum(v for u, v in out.items() if u not in excluded)
        if total > 0:
            out = {u: 0. if u in excluded else p/total for u, p in out.items()}
    changed = min(out, key=lambda u: (-out[u], u)) != min(probabilities, key=lambda u: (-probabilities[u], u))
    return out, {'refuted_by_mate_in_one': refuted, 'refuted_by_forced_mate': long_refuted,
                 'proven_mates': wins, 'changed_move': changed,
                 'checked_for_mate_in_one': checked,
                 'visited_nodes': budget.visited, 'budget_stop': stopped,
                 'limits': 'Only completed proofs affect moves; untested moves are not certified safe.'}
