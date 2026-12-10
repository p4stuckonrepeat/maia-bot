"""Experimental Tal v11: mode-conditioned, policy-guided two-sided reasoning.

The foundation is frozen. Search compares concrete continuations using its
native WDL head, with a bounded policy prior; it awards no points for looking
aggressive, making an error, or imitating a timing pattern.
"""
from __future__ import annotations

import math
import time

from research.v6_independent.adaptive_research_v72 import reply_pool
from research.v6_independent.long_horizon import legal_distribution, push, ranked
from tal.v10_policy import (
    BudgetReached, Profile, Tal10, TalSearch, PROFILES as V10_PROFILES,
    CORRECTION_LOGIT_RANGE, immediate_choice, leaf_value as v10_leaf_value,
)
from tal.v10_style import HistoricalStyle


PROFILES = {**V10_PROFILES, "classical": Profile(6, 3, 3, 129, 15.)}
EXTRA_OWN_BRANCHES = {"bullet": 0, "blitz": 3, "rapid": 3, "classical": 9}
MODEL_BATCH_SIZE = {"bullet": 1, "blitz": 2, "rapid": 4, "classical": 8}


def leaf_value(board, side, pred):
    """A claim is an option for its owner, never a compulsory game ending."""
    value = v10_leaf_value(board, side, pred)
    if not board.is_game_over(claim_draw=False) and board.can_claim_draw():
        value = max(value, .5) if board.turn == side else min(value, .5)
    return value


def own_candidates(board, pred):
    immediate, _ = immediate_choice(board)
    if immediate is not None:
        return [immediate], {immediate: 1.}
    p = legal_distribution(board, pred)
    top = ranked(p, 2)
    # A branch that cannot beat the first choice under this bounded correction
    # need not spend any additional neural evaluations.
    if len(top) == 2 and p[top[0]] > math.exp(CORRECTION_LOGIT_RANGE)*p[top[1]]:
        top = top[:1]
    return top, p


class TalSearch11(TalSearch):
    def __init__(self, ref, style=None, mode="rapid", *, condition_mode=True,
                 own_branches=True, claim_options=True):
        if mode not in PROFILES:
            raise ValueError("unknown time-control mode")
        super().__init__(ref, style or HistoricalStyle(), mode)
        self.mode = mode
        self.profile = PROFILES[mode]
        self.condition_mode = condition_mode
        self.own_branches = own_branches
        self.claim_options = claim_options
        self.continuation_evidence = []

    def batch(self, boards):
        if self.last_boards + len(boards) > self.profile.max_boards:
            raise BudgetReached("boards")
        result = []
        size = MODEL_BATCH_SIZE[self.mode]
        for start in range(0, len(boards), size):
            if self.last_boards and time.monotonic() >= self.deadline:
                raise BudgetReached("time")
            chunk = boards[start:start+size]
            self.last_boards += len(chunk)
            result.extend(self.predict(chunk))
        # A partial group never reaches the search: BudgetReached discards it
        # and the caller retains its last fully evaluated horizon. The soft
        # deadline can still overshoot by one small, indivisible model call.
        return result

    def predict(self, boards):
        import torch
        from chessds_dsc.predictor import PositionInput
        active = [(i, b) for i, b in enumerate(boards)
                  if not b.is_game_over(claim_draw=False)]
        out = [None]*len(boards)
        if active:
            with torch.inference_mode():
                predictions = self.ref.net.predict_batch([
                    PositionInput(b, time_control=self.mode if self.condition_mode else "classical")
                    for _, b in active])
            for (i, b), pred in zip(active, predictions, strict=True):
                legal_distribution(b, pred)
                expected = self.mode if self.condition_mode else "classical"
                if pred.inputs.time_control != expected:
                    raise ValueError("native time-control conditioning mismatch")
                out[i] = pred
        return out

    def value(self, board, side, pred):
        return (leaf_value if self.claim_options else v10_leaf_value)(board, side, pred)

    def scores(self, lines, predictions, side):
        groups = {}
        for (root, weight, board), pred in zip(lines, predictions, strict=True):
            groups.setdefault(root, []).append((weight, self.value(board, side, pred)))
        return {u: .4*sum(w*v for w, v in group)+.6*min(v for _, v in group)
                for u, group in groups.items()}

    def advance(self, lines, predictions, side):
        # Preserve every first defender response while adding alternatives for
        # our side. Otherwise a single mistaken rollout can erase a sound plan.
        pools, uncertainty = [], []
        for i, ((_, _, board), pred) in enumerate(zip(lines, predictions, strict=True)):
            if pred is None:
                pools.append(([None], {}))
                continue
            moves, p = own_candidates(board, pred)
            pools.append((moves[:1], p))
            if len(moves) > 1 and self.own_branches:
                uncertainty.append((math.log(max(p[moves[0]], 1e-30)/max(p[moves[1]], 1e-30)), i, moves[1]))
        for _, i, u in sorted(uncertainty)[:EXTRA_OWN_BRANCHES[self.mode]]:
            pools[i][0].append(u)

        own, owners, own_moves = [], [], []
        for i, ((_, _, board), (moves, _)) in enumerate(zip(lines, pools, strict=True)):
            for u in moves:
                own.append(board if u is None else push(board, u))
                owners.append(i)
                own_moves.append(u)
        opponent = self.batch(own)
        replies, reply_owner, reply_moves = [], [], []
        for j, (board, pred) in enumerate(zip(own, opponent, strict=True)):
            pool = [None] if pred is None else reply_pool(board, legal_distribution(board, pred), 2)
            for u in pool:
                replies.append(board if u is None else push(board, u))
                reply_owner.append(j)
                reply_moves.append(u)
        evaluated = self.batch(replies)

        worst = {}
        for j, u, board, pred in zip(reply_owner, reply_moves, replies, evaluated, strict=True):
            value = self.value(board, side, pred)
            if j not in worst or (value, u or "") < (worst[j][0], worst[j][3] or ""):
                worst[j] = (value, board, pred, u)
        selected = {}
        for j, i in enumerate(owners):
            value, board, pred, response = worst[j]
            p = pools[i][1]
            prior = p[own_moves[j]] if own_moves[j] in p else 1.
            # Compare logical alternatives without replacing the human-trained
            # foundation's policy by an unrestricted value maximizer.
            score = math.log(max(prior, 1e-30))+CORRECTION_LOGIT_RANGE*(value-.5)
            if i not in selected or (score, own_moves[j] or "") > (selected[i][0], selected[i][4] or ""):
                selected[i] = (score, board, pred, value, own_moves[j], response, prior)
        evidence = []
        for i, (root, _, _) in enumerate(lines):
            _, _, _, value, move, response, prior = selected[i]
            evidence.append({"root": root, "own_move": move, "defender_reply": response,
                             "native_prior": prior, "worst_sampled_value": value,
                             "own_alternatives": len(pools[i][0])})
        # Commit explanations only after the entire horizon has been evaluated.
        self.continuation_evidence.append(evidence)
        return ([(root, weight, selected[i][1]) for i, (root, weight, _) in enumerate(lines)],
                [selected[i][2] for i in range(len(lines))])

    def weights(self, board):
        self.continuation_evidence = []
        p = super().weights(board)
        from tal.v11_tactics import guard
        tactical_started = time.monotonic()
        p, tactical = guard(board, p, self.mode)
        tactical['elapsed_ms'] = round((time.monotonic()-tactical_started)*1000, 3)
        self.last_stats['elapsed_ms'] = round(self.last_stats.get('elapsed_ms', 0.)+tactical['elapsed_ms'], 3)
        self.last_stats.update(
            native_time_control=self.mode if self.condition_mode else "classical",
            own_branching=self.own_branches,
            claim_options=self.claim_options,
            continuation_evidence=self.continuation_evidence,
            root_scores=self.last_continuation_scores or {},
            tactical_proofs=tactical,
        )
        if tactical['refuted_by_mate_in_one'] or tactical['refuted_by_forced_mate'] or tactical['proven_mates']:
            self.last_stats.pop('same_search_winner_guaranteed', None)
        return p


class Tal11(Tal10):
    def __init__(self, ref, style=None, book=None):
        super().__init__(ref, style, book)
        self.policies = {mode: TalSearch11(ref, self.style, mode) for mode in PROFILES}
        self.last_source = "TAL11"

    def select(self, board, mode="rapid", seed=None):
        move = super().select(board, mode, seed)
        self.last_source = self.last_source.replace("TAL10_NATIVE_", "TAL11_NATIVE_")
        proof = self.last_stats.get('tactical_proofs', {})
        if proof.get('proven_mates') and move in proof['proven_mates']:
            self.last_source = 'TAL11_PROVEN_MATE'
        elif proof.get('changed_move'):
            self.last_source = 'TAL11_TACTICAL_GUARD'
        return move


def load_practice(checkpoint, threads=2):
    from research.v6_independent.foundation_loader import load
    return Tal11(load(checkpoint, "dsc-150m", threads=threads))
