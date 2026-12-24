"""Small profile-specific decisions for local practice."""
import math
import chess
import numpy as np

def finish_mate(board: chess.Board, selected: chess.Move) -> chess.Move:
    """Finish an available mate in one. Preserve the selected move if it mates."""
    for move in [selected]+[m for m in board.legal_moves if m!=selected]:
        if not board.gives_check(move):
            continue
        board.push(move)
        try:
            if board.is_checkmate():
                return move
        finally:
            board.pop()
    return selected

def bullet_tail(seconds: float, base: float, clock: float, knee_units: float = 2.) -> float:
    """Compress only upper-tail delays; reserve more time in the final quarter."""
    unit=base/60
    knee=unit*(1 if clock<base/4 else knee_units)
    if seconds<=knee:
        return seconds
    return knee + unit*math.log1p((seconds-knee)/unit)

def book_distribution(q: np.ndarray, wp: np.ndarray, beta: float,
                      discount: float, margin: float) -> np.ndarray:
    """Return some weight to the repertoire without reviving cut-off moves.

    Discount the engine penalty only on the first few points of win probability.
    For larger gaps every additional point still carries the full penalty.
    """
    adjusted = q * np.exp(beta * discount * np.minimum(wp.max() - wp, margin))
    return adjusted / adjusted.sum()


def decision_delay(seconds: float, base: float, clock: float, phase: str,
                   familiar: bool, recapture: bool, forced: bool,
                   uncertainty: float, config: dict) -> float:
    """Adjust a sampled delay without taking another draw or changing game pace."""
    if phase == 'opening' and not recapture and not forced:
        key = 'familiar_time_scale' if familiar else 'opening_time_scale'
        seconds *= config.get(key, 1.)
    if not recapture and not forced:
        # The existing residual model already responds to low clocks.
        # Avoid the old three-second plateau when the decision bonus applies.
        extra = config.get('decision_time_scale', 0.) * uncertainty
        if clock < base * config.get('scramble_below', 0.):
            extra += config.get('pressure_time_scale', 0.)
        seconds *= 1 + extra
    if config.get('bullet_tail') and phase != 'opening':
        knee = config.get('bullet_knee_units', 2.)
        seconds = bullet_tail(seconds, base, clock, knee)
    return min(clock * .35, seconds)
