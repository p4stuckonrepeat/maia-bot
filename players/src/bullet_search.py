"""Bounded Stockfish review for Caruana computer practice."""
import logging
import math

import chess.engine
import numpy as np


def budget(seconds, probabilities, familiar):
    """Seconds and line count. Spend more when the player model is torn."""
    if seconds <= 3:
        return .012, 1
    if seconds <= 10:
        return .040, 2
    if familiar:
        return .075, 5
    uncertainty = 1 - probabilities.max()
    return min(seconds / 100, .13 + .14 * uncertainty), 3


def blend(board, moves, prior, lines):
    """Keep Caruana's favorites within a narrow band of the best line."""
    weights = np.zeros_like(prior)
    scores = {}
    for line in lines:
        if not line.get("pv") or "score" not in line:
            continue
        move = line["pv"][0]
        if move in moves:
            scores[moves.index(move)] = line["score"].pov(board.turn).score(mate_score=100000)
    if not scores:
        return None
    best = max(scores.values())
    for i, score in scores.items():
        gap = best - score
        # Always finish a forced mate by the shortest route. Never trade a
        # viable defense for a familiar move that permits a forced mate.
        if gap > 32 or (gap and abs(best) > 90000):
            continue
        # Floor admits strong resources even if the tactical shortlist missed
        # them. Temper the prior so close alternatives get played across games.
        weights[i] = (.025 + prior[i]) ** .58 * math.exp(-gap / 13)
    return weights / weights.sum()


class BulletSearch:
    """One reusable single-thread process, called under the player lock."""

    def __init__(self, path):
        self.path = path
        self.status = "cold"
        self.engine = None

    def close(self):
        if self.engine is not None:
            self.engine.close()
            self.engine = None

    def review(self, board, moves, prior, seconds, familiar):
        duration, count = budget(seconds, prior, familiar)
        try:
            if self.engine is None:
                # Cold Fly workers must load both NNUE networks before the
                # UCI handshake. Keep this separate from the per-move timeout.
                self.engine = chess.engine.SimpleEngine.popen_uci(self.path, timeout=12.)
                self.engine.ping()
                self.engine.timeout = 1.
            lines = self.engine.analyse(board, chess.engine.Limit(time=float(duration)),
                                        multipv=min(count, len(moves)),
                                        info=chess.engine.INFO_SCORE | chess.engine.INFO_PV)
            weights = blend(board, moves, prior, lines)
            self.status = "ready" if weights is not None else "no_lines"
            return weights
        except (OSError, TimeoutError, chess.engine.EngineError) as error:
            stage = "start" if self.engine is None else "search"
            self.status = f"{stage}_{type(error).__name__}"
            logging.exception("Caruana search unavailable, using neural review")
            self.close()
            return None
