"""Experimental Tal v11: mode-conditioned, policy-guided two-sided reasoning.

The foundation is frozen. Search compares concrete continuations using its
native WDL head, with a bounded policy prior; it awards no points for looking
aggressive, making an error, or imitating a timing pattern.
"""
from __future__ import annotations

import math
import time
import random

import chess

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
        self.clock_allocation = None
        self.last_call_seconds = .5
        self.completed_root = None

    def batch(self, boards):
        if self.last_boards + len(boards) > self.profile.max_boards:
            raise BudgetReached("boards")
        result = []
        size = MODEL_BATCH_SIZE[self.mode]
        for start in range(0, len(boards), size):
            if (self.last_boards or self.clock_allocation is not None) and time.monotonic() >= self.deadline:
                raise BudgetReached("time")
            chunk = boards[start:start+size]
            self.last_boards += len(chunk)
            started = time.monotonic()
            part = self.predict(chunk)
            elapsed = time.monotonic() - started
            if self.mode == "bullet":
                # One slow forward should not force emergency play forever.
                self.last_call_seconds = max(elapsed, .85 * self.last_call_seconds)
            else:
                self.last_call_seconds = max(self.last_call_seconds, elapsed)
            if self.last_boards == 1 and len(part)==1:
                self.completed_root = legal_distribution(chunk[0],part[0])
            result.extend(part)
            if self.clock_allocation is not None and time.monotonic() >= self.deadline:
                raise BudgetReached("time")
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
        weights_started=time.monotonic()
        self.continuation_evidence = []
        self.completed_root = None
        try:
            p = super().weights(board)
        except BudgetReached:
            if self.completed_root is None:
                raise
            p = self.completed_root
            self.last_depth = 0
            self.last_stats = {'depth':0,'evaluated_boards':self.last_boards,
                               'elapsed_ms':1000*(time.monotonic()-weights_started),'budget_stop':'time','fast_path':'completed_root'}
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


def bullet_emergency_prior(board):
    """Rank legal moves cheaply when there is no time for inference."""
    piece_values = (0, 100, 320, 330, 500, 900, 0)
    scores = {}
    for move in board.legal_moves:
        piece = board.piece_type_at(move.from_square)
        captured = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
        score = piece_values[captured or 0]
        if move.promotion:
            score += piece_values[move.promotion] - piece_values[chess.PAWN]
        if board.is_castling(move):
            score += 45
        else:
            child = board.copy(stack=False)
            child.push(move)
            if child.is_attacked_by(child.turn, move.to_square):
                score -= piece_values[move.promotion or piece]
        file = chess.square_file(move.to_square)
        rank = chess.square_rank(move.to_square)
        score += 14 - abs(2 * file - 7) - abs(2 * rank - 7)
        if piece in (chess.KNIGHT, chess.BISHOP) and chess.square_rank(move.from_square) == (0 if board.turn else 7):
            score += 8
        scores[move.uci()] = score

    # Keep every move eligible if the tactical guard disproves the top choice.
    ordered = sorted(scores, key=lambda u: (-scores[u], u))
    total = len(ordered) * (len(ordered) + 1) / 2
    return {u: (len(ordered) - i) / total for i, u in enumerate(ordered)}


class Tal11(Tal10):
    def __init__(self, ref, style=None, book=None):
        super().__init__(ref, style, book)
        self.policies = {mode: TalSearch11(ref, self.style, mode) for mode in PROFILES}
        self.last_source = "TAL11"

    def select_clocked(self, board, mode, seed, clock):
        from tal.v11_clock import allocate
        from tal.v11_tactics import guard
        allocation=allocate(board,clock,random.lognormvariate(0,.25))
        policy=self.policies[mode]
        if allocation['budget_seconds'] <= policy.last_call_seconds:
            quick, reason=immediate_choice(board)
            if quick is None:
                if mode == 'bullet':
                    native = bullet_emergency_prior(board)
                    if getattr(policy, "personality", None):
                        native = policy.personality.apply(board, native)
                else:
                    count = board.legal_moves.count()
                    native = {m.uci(): 1 / count for m in board.legal_moves}
                p,proof=guard(board,native,mode)
                quick=min(p,key=lambda u:(-p[u],u));reason='CLOCK_EMERGENCY'
            self.last_source='TAL11_'+reason
            self.last_stats={'depth':0,'evaluated_boards':0,'clock':allocation,
                             'fast_path':'clock_emergency','inference_calls':0}
            self.last_policy=None
            return quick
        original=policy.profile
        policy.clock_allocation=allocation
        policy.profile=Profile(original.max_depth,original.root_k,original.reply_k,
                               max(original.max_boards,256) if mode in ('rapid','classical') else original.max_boards,
                               allocation['budget_seconds'])
        try:
            u=self.select(board,mode,seed)
            self.last_stats={**self.last_stats,'clock':allocation}
            return u
        finally:
            policy.profile=original
            policy.clock_allocation=None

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
