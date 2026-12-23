"""Server-owned practice-board opponent, separate from the shared move service.

Only the isolated session controller may call pick_hikaru. It must own the
position and hold the existing model worker lock for this entire operation.
No external position, rating, priors, clock, seed, or model selection is accepted.
The numeric scope reproduces the frozen legacy FEN-only K400/2578 comparison;
"3200" identifies the selected practice profile, not a measured Elo.
"""
from functools import lru_cache
from math import exp, isfinite
from pathlib import Path
from types import SimpleNamespace

import chess

from . import dsc_native as native
from .dsc_middlegame import MAX_TILT, move_features, profile_config, style_score
from .dsc_personality import adapt_opening, recorded_choices
from .dsc_policy import MODEL_ID, REFERENCE_ELO
from .isolated_hikaru_residual import OfflinePracticeScope, apply, load_frozen

_SCOPE = OfflinePracticeScope(offline_practice=True)


@lru_cache(maxsize=1)
def _coefficients():
    return load_frozen(Path(__file__).with_name("isolated_hikaru_weights.json"))


class _ObservedBatch:
    """Request-local observation of the original WDL pass; no extra inference."""
    def __init__(self, base):
        self.base = base
        self.calls = 0
        self.values = {}

    def predict_batch(self, inputs):
        self.calls += 1
        results = self.base.predict_batch(inputs)
        # Original outcome_scores validates each scalar before using it. The
        # capture matches exact child positions and fails closed on ambiguity.
        try:
            pairs = list(zip(inputs, results, strict=True))
            values = {}
            for item, result in pairs:
                fen = item.board.fen()
                if fen in values or (item.white_elo, item.black_elo, item.time_control,
                                      item.rating_system, item.venue) != (
                        REFERENCE_ELO, REFERENCE_ELO, "bullet", "other", "online"):
                    return results
                values[fen] = result.wdl
            self.values = values
        except (AttributeError, ArithmeticError, TypeError, ValueError):
            self.values = {}
        return results

    def scores(self, board, pool):
        scores = {}
        expected = set()
        for uci in pool:
            child = board.copy(stack=7)
            child.push_uci(uci)
            outcome = child.outcome()
            if outcome is not None:
                value = .5 if outcome.winner is None else float(outcome.winner == board.turn)
            else:
                fen = child.fen()
                expected.add(fen)
                wdl = self.values.get(fen)
                if wdl is None:
                    return {}
                value = (wdl.win if child.turn == board.turn else wdl.loss) + .5 * wdl.draw
            if not isfinite(value) or not 0 <= value <= 1:
                return {}
            scores[uci] = value
        if set(self.values) != expected or self.calls != int(bool(expected)):
            return {}
        return scores


def _choose_fixed(policy, board, log_priors, rng):
    """Private fixed comparator path; only pick_hikaru uses it in the server.

    Separate from native.choose so no global hook, patch, or new argument can
    affect the existing /move route. Share the existing pure sampling helpers,
    historical opening adaptation, feature calculation and WDL gate directly.
    """
    priors, opening = adapt_opening(board, "hiraku", log_priors)
    roots = sorted(priors, key=lambda u: (-priors[u], u))[:6]
    best = priors[roots[0]]
    book = opening.source == "dsc-historical-opening"
    sampling = native.position_sampling(board, roots, priors, 400, book=book)
    pool = [u for u in roots if priors[u] - best >= -sampling.gap]
    prior_weights = {}
    if not book and len(pool) > 1:
        details = move_features(board, tuple(pool))
        weights = {u: style_score("hiraku", details[u], target=3200, control="bullet") for u in pool}
        if not all(isfinite(w) and abs(w) <= MAX_TILT for w in weights.values()):
            raise RuntimeError("Invalid isolated practice style weights")
        # Only the existing model's original gate may evaluate outcomes. The
        # wrapper observes one pass without touching the model or gate globally.
        if getattr(policy, "_model", None) is not None:
            captured = _ObservedBatch(policy._model)
            gate = native.gate_bonuses(board, "hiraku", weights, details,
                                       SimpleNamespace(_model=captured), "bullet", None,
                                       style_target=3200)
            if gate and gate.get("checked", 0) > 0 and not (gate.get("busy") or gate.get("unavailable")):
                cfg = profile_config("hiraku")
                # Refuse to transfer the locked residual if the audited base
                # changes. The unchanged native style comparator remains usable.
                if (cfg.weights == cfg.legacy_weights and cfg.offer_tilt == 0.
                        and cfg.max_wdl_drop == .010 and gate.get("positions") == len(pool)):
                    scores = captured.scores(board, pool)
                    weights = apply(board, weights, details, scores, gate, _SCOPE, _coefficients())
        if any(weights[u] != weights[pool[0]] for u in pool[1:]):
            prior_weights = weights
    scale = min(1., 2 * (1 - sampling.confidence))
    mixed = {u: (priors[u] - best) / sampling.temperature
             + scale * prior_weights.get(u, 0.) / sampling.temperature for u in pool}
    peak = max(mixed.values())
    odds = [exp(mixed[u] - peak) for u in pool]
    if not book and len(pool) > 1 and sampling.confidence < .75:
        native.mix_runner_up(pool, mixed, odds)
    move = chess.Move.from_uci(rng.choices(pool, odds, k=1)[0])
    if move not in board.legal_moves:
        raise RuntimeError("Isolated practice selection returned an illegal move")
    return move


def pick_hikaru(policy, board, rng):
    """Play exactly one black move in a standard-start, server-owned practice game.

    Preserve the full board history at the controller for legal game state and
    draw handling. Use a stackless copy solely for the validated model input.
    Return a Move, not scores, candidates, model details or any external hint.
    """
    if (type(board) is not chess.Board or board.chess960 or board.turn != chess.BLACK
            or not board.move_stack or board.root().fen() != chess.STARTING_FEN
            or not board.is_valid() or board.is_game_over(claim_draw=True)):
        raise ValueError("Expected an unfinished server-owned practice game, black to move")
    root = board.copy(stack=False)
    opening = recorded_choices(root, "hiraku")
    if opening:
        move = chess.Move.from_uci(rng.choices(list(opening), list(opening.values()), k=1)[0])
    else:
        prediction = policy.predict(root, time_control="bullet")
        if (prediction.model_id != MODEL_ID or prediction.history_plies != 0
                or prediction.time_control != "bullet"):
            raise RuntimeError("Unexpected isolated practice policy inputs")
        move = _choose_fixed(policy, root, prediction.log_priors, rng)
    if move not in board.legal_moves:
        raise RuntimeError("Isolated practice returned an illegal move")
    return move
