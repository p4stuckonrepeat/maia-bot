"""Tal v10: causal history, bounded native search, and validated style residual."""
from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass
import hashlib
import math
import random
import time

import chess

from research.v6_independent.adaptive_research_v72 import (
    ResearchPolicy, DiverseBook, quiet_gain, reply_pool, triggers,
)
from research.v6_independent.long_horizon import legal_distribution, push, ranked, unit_interval
from tal.v10_style import HistoricalStyle
from tal.v10_book import historical_choice


@dataclass(frozen=True)
class Profile:
    max_depth: int
    root_k: int
    reply_k: int
    max_boards: int
    soft_seconds: float


PROFILES = {
    # One neural root evaluation plus an immediate mate check. A full two-ply
    # batch took >1s on the development CPU, too much for a fast profile.
    "bullet": Profile(1, 3, 2, 1, .35),
    "blitz": Profile(4, 3, 3, 49, 2.5),
    "rapid": Profile(6, 3, 3, 93, 7.),
    "classical": Profile(6, 3, 3, 93, 15.),
}

# The shortcut and the actual correction share this bound. A candidate's
# relative search multiplier can change by at most exp(2.5). This is a bound
# on this selector, not a claim that the native move is objectively correct.
CORRECTION_LOGIT_RANGE = 2.5


def correction(p, scores):
    bounded = {u: unit_interval(v, "search score") for u, v in scores.items()}
    mass = sum(p[u] for u in bounded)
    z = {u: p[u]*math.exp(CORRECTION_LOGIT_RANGE*(v-.5)) for u, v in bounded.items()}
    total = sum(z.values())
    if mass <= 0 or total <= 0:
        raise ValueError("invalid search correction mass")
    return {u: mass*z[u]/total if u in z else v for u, v in p.items()}


def rank_invariant_winner(p):
    top = ranked(p, 2)
    if len(top) == 1:
        return top[0]
    if p[top[0]] > math.exp(CORRECTION_LOGIT_RANGE)*p[top[1]]*(1+1e-9):
        return top[0]
    return None


def immediate_choice(board):
    """Return only provable local decisions: a sole legal move or mate in one."""
    legal = list(board.legal_moves)
    if len(legal) == 1:
        return legal[0].uci(), "FORCED"
    # Calling is_checkmate for every quiet candidate is unnecessary.
    mates = [m.uci() for m in legal if board.gives_check(m) and push(board, m.uci()).is_checkmate()]
    return (min(mates), "MATE_IN_ONE") if mates else (None, None)


class BudgetReached(Exception):
    pass


def history_key(board):
    # Same final FEN can have different repetitions and neural history inputs.
    text = board.root().fen() + "|" + " ".join(m.uci() for m in board.move_stack)
    return hashlib.sha256(text.encode()).hexdigest()


def leaf_value(board, side, pred):
    end = board.outcome(claim_draw=False)
    if end is not None:
        return .5 if end.winner is None else float(end.winner == side)
    if pred is None:
        raise ValueError("missing nonterminal prediction")
    win, draw, loss = (float(getattr(pred.wdl, name)) for name in ("win", "draw", "loss"))
    if any(not math.isfinite(v) or not 0 <= v <= 1 for v in (win, draw, loss)) or abs(win+draw+loss-1) > 2e-6:
        raise ValueError("invalid native WDL")
    return unit_interval((win if board.turn == side else loss)+.5*draw, "native value")


class TalSearch(ResearchPolicy):
    def __init__(self, ref, style, mode="rapid"):
        super().__init__(ref)
        self.style = style
        self.profile = PROFILES[mode]
        self.last_stats = {}
        self.last_root_distribution = None
        self.last_continuation_scores = None

    def predict(self, boards):
        # A claimable draw is optional. Only automatic terminal positions
        # suppress a recommendation on an external board.
        import torch
        from chessds_dsc.predictor import PositionInput
        active = [(i, b) for i, b in enumerate(boards) if not b.is_game_over(claim_draw=False)]
        out = [None] * len(boards)
        if active:
            with torch.inference_mode():
                preds = self.ref.net.predict_batch([PositionInput(b) for _, b in active])
            for (i, b), pred in zip(active, preds, strict=True):
                legal_distribution(b, pred)
                out[i] = pred
        return out

    def batch(self, boards):
        if self.last_boards + len(boards) > self.profile.max_boards:
            raise BudgetReached("boards")
        if self.last_boards and time.monotonic() >= self.deadline:
            raise BudgetReached("time")
        self.last_boards += len(boards)
        return self.predict(boards)

    def scores(self, lines, predictions, side):
        groups = {}
        for (root, weight, board), pred in zip(lines, predictions, strict=True):
            groups.setdefault(root, []).append((weight, leaf_value(board, side, pred)))
        return {u: .4*sum(w*v for w, v in group)+.6*min(v for _, v in group)
                for u, group in groups.items()}

    def advance(self, lines, predictions, side):
        own = [(root, weight, board if pred is None else
                push(board, ranked(legal_distribution(board, pred), 1)[0]))
               for (root, weight, board), pred in zip(lines, predictions, strict=True)]
        opponent = self.batch([board for _, _, board in own])
        boards, owners = [], []
        for i, ((_, _, board), pred) in enumerate(zip(own, opponent, strict=True)):
            pool = [None] if pred is None else reply_pool(board, legal_distribution(board, pred), 2)
            for uci in pool:
                boards.append(board if uci is None else push(board, uci))
                owners.append(i)
        preds = self.batch(boards)
        selected = {}
        for i, board, pred in zip(owners, boards, preds, strict=True):
            v = leaf_value(board, side, pred)
            if i not in selected or v < selected[i][0]:
                selected[i] = (v, board, pred)
        return ([(root, weight, selected[i][1]) for i, (root, weight, _) in enumerate(own)],
                [selected[i][2] for i in range(len(own))])

    def weights(self, board):
        if board.is_game_over(claim_draw=False):
            raise ValueError("terminal position")
        started = time.monotonic()
        self.deadline = started + self.profile.soft_seconds
        self.last_boards = 0
        self.last_root_distribution = None
        self.last_continuation_scores = None
        self.decisions += 1
        immediate, reason = immediate_choice(board)
        if immediate is not None:
            self.last_depth = 1
            self.last_stats = {"depth": 1, "evaluated_boards": 0, "triggers": [],
                               "budget_stop": None, "fast_path": reason.lower(),
                               "elapsed_ms": round(1000*(time.monotonic()-started), 1),
                               "style_enabled": False}
            return {m.uci(): float(m.uci() == immediate) for m in board.legal_moves}
        raw = legal_distribution(board, self.batch([board])[0])
        p = self.style.apply(board, raw)
        self.last_root_distribution = dict(p)
        invariant = rank_invariant_winner(p)
        if invariant is not None:
            self.last_depth = 0
            self.last_stats = {"depth": 0, "evaluated_boards": self.last_boards,
                               "triggers": [], "budget_stop": None,
                               "fast_path": "policy_rank_invariant",
                               "same_search_winner_guaranteed": True,
                               "elapsed_ms": round(1000*(time.monotonic()-started), 1),
                               "style_enabled": bool(self.style.strength)}
            return p
        mates = [u for u in p if push(board, u).is_checkmate()]
        if mates:
            selected = ranked({u: p[u] for u in mates}, 1)[0]
            self.last_depth = 1
            q = {u: float(u == selected) for u in p}
            reasons, stopped = ["mate"], None
        else:
            q, reasons, stopped = p, [], None
            self.last_depth = 0
            top = ranked(p, self.profile.root_k)
            quiet = [u for u in p if u not in top and p[u] >= .025 and quiet_gain(board, u) >= 2]
            if quiet and self.profile.max_depth >= 4:
                top.append(max(quiet, key=lambda u: (quiet_gain(board, u), p[u], u)))
            try:
                children = [push(board, u) for u in top]
                predictions = self.batch(children)
                lines, coverage = [], []
                for u, child, pred in zip(top, children, predictions, strict=True):
                    if pred is None:
                        lines.append((u, 1., child)); coverage.append(1.)
                        continue
                    replies = legal_distribution(child, pred)
                    pool = reply_pool(child, replies, self.profile.reply_k)
                    mass = sum(replies[r] for r in pool)
                    if mass <= 0:
                        raise ValueError("zero reply coverage")
                    coverage.append(mass)
                    lines.extend((u, replies[r]/mass, push(child, r)) for r in pool)
                preds = self.batch([b for _, _, b in lines])
                s2 = self.scores(lines, preds, board.turn)
                self.last_continuation_scores = dict(s2)
                q = correction(p, s2)
                self.last_depth = 2
                reasons = triggers(board, p, top, coverage, max(s2.values())-min(s2.values()))
                if reasons and self.profile.max_depth >= 4:
                    lines4, preds4 = self.advance(lines, preds, board.turn)
                    s4 = self.scores(lines4, preds4, board.turn)
                    self.last_continuation_scores = {u:.3*s2[u]+.7*s4[u] for u in s2}
                    q = correction(p, {u: .3*s2[u]+.7*s4[u] for u in s2})
                    self.last_depth = 4
                    drift = max(abs(s4[u]-s2[u]) for u in s2)
                    if self.profile.max_depth >= 6 and (
                        set(reasons) & {"forcing", "quiet_pressure", "imbalance", "volatile"}
                        or drift >= .10 or ranked(correction(p, s4), 1) != ranked(correction(p, s2), 1)
                    ):
                        lines6, preds6 = self.advance(lines4, preds4, board.turn)
                        s6 = self.scores(lines6, preds6, board.turn)
                        self.last_continuation_scores = {u:.15*s2[u]+.30*s4[u]+.55*s6[u] for u in s2}
                        q = correction(p, {u: .15*s2[u]+.30*s4[u]+.55*s6[u] for u in s2})
                        self.last_depth = 6
            except BudgetReached as exc:
                # Keep the last completely evaluated horizon. Partial lines
                # must never overwrite a complete shallower result.
                stopped = str(exc)
        self.last_stats = {"depth": self.last_depth, "evaluated_boards": self.last_boards,
                           "triggers": reasons, "budget_stop": stopped,
                           "elapsed_ms": round(1000*(time.monotonic()-started), 1),
                           "style_enabled": bool(self.style.strength)}
        self.counts.update([f"depth_{self.last_depth}"])
        return q


class Tal10:
    def __init__(self, ref, style=None, book=None):
        self.style = style or HistoricalStyle()
        self.policies = {mode: TalSearch(ref, self.style, mode) for mode in PROFILES}
        self.book = book if book is not None else DiverseBook()
        self.cache = OrderedDict()
        self.last_source = "TAL10"
        self.last_stats = {}
        self.last_policy = None

    def opening_book(self, mode):
        return self.book

    def select(self, board, mode="rapid", seed=None):
        if mode not in PROFILES:
            raise ValueError("unknown time-control mode")
        if board.is_game_over(claim_draw=False):
            raise ValueError("terminal position")
        key = (mode, history_key(board), seed)
        if key in self.cache:
            u, source, stats, probability = self.cache.pop(key)
            self.cache[key] = (u, source, stats, probability)
            self.last_source, self.last_stats, self.last_policy = source, {**stats, "cache_hit": True}, probability
            return u
        started = time.monotonic()
        u, immediate_reason = immediate_choice(board)
        probability = None
        if immediate_reason:
            source = immediate_reason
            stats = {"depth": 1, "evaluated_boards": 0, "style_enabled": False,
                     "fast_path": immediate_reason.lower()}
        else:
            rng = random.Random(f"tal10:{seed or ''}:{history_key(board)}")
            book = self.opening_book(mode)
            u = historical_choice(book.data,board,seed,mode=mode) if hasattr(book,'data') else book.pick(board,rng)
        if not immediate_reason and u is not None:
            source = "BOOK_HIKARU_HISTORICAL" if book is not self.book else "BOOK_TAL_HISTORICAL"
            stats = {"depth": 0, "evaluated_boards": 0, "style_enabled": False}
        elif not immediate_reason:
            policy = self.policies[mode]
            p = policy.weights(board)
            u = ranked(p, 1)[0]
            probability = p[u]
            source = f"TAL10_NATIVE_{policy.last_depth}PLY"
            stats = dict(policy.last_stats)
        stats.setdefault("elapsed_ms", round(1000*(time.monotonic()-started), 1))
        stats.update(mode=mode, history_plies=len(board.move_stack), cache_hit=False)
        self.last_source, self.last_stats, self.last_policy = source, stats, probability
        self.cache[key] = (u, source, stats, probability)
        if len(self.cache) > 256:
            self.cache.popitem(last=False)
        return u

    def __call__(self, board):
        return self.select(board)

    def pick_seeded(self, board, seed=None):
        return self.select(board, seed=seed)


def load_practice(checkpoint, threads=2):
    from research.v6_independent import foundation_loader
    return Tal10(foundation_loader.load(checkpoint, "dsc-150m", threads=threads))
