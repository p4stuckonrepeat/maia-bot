"""Small player-model contrast; no tactical or material evaluation."""
from math import exp, isfinite

from .maia_guard import MaiaChoice

CONTRAST_SCALE = .30
MAX_LOG_CONTRAST = 2.
TEMPERATURE = .85
MIN_RELATIVE_LOGP = -2.302585093  # 10% of the favorite's own probability


def signature_roots(board, own, size):
    if any(not isfinite(own.get(move.uci(), float("nan"))) for move in board.legal_moves):
        raise ValueError("Finite Maia priors required for every legal move")
    return tuple(sorted(board.legal_moves, key=lambda move: (-own[move.uci()], move.uci()))[:size])


def contrast_needed(roots, own, sample):
    if len(roots) <= 1:
        return False
    gap = own[roots[1].uci()] - own[roots[0].uci()]
    # A peer cannot affect the only eligible choice, even during sampling.
    return gap >= MIN_RELATIVE_LOGP if sample else -gap < TEMPERATURE * CONTRAST_SCALE * MAX_LOG_CONTRAST


def choose_signature(roots, own, other=None, *, rng=None):
    """Own Maia supplies all moves. The other player can only break a close tie."""
    anchor = roots[0].uci()
    if other is not None and any(not isfinite(other.get(m.uci(), float("nan"))) for m in roots):
        raise ValueError("Finite comparison priors required for Maia shortlist")
    center = own[anchor] - other[anchor] if other is not None else 0.
    ranked = []
    for move in roots:
        uci = move.uci()
        gap = own[uci] - own[anchor]
        if gap < MIN_RELATIVE_LOGP:
            continue
        relative = own[uci] - other[uci] - center if other is not None else 0.
        tilt = CONTRAST_SCALE * min(MAX_LOG_CONTRAST, max(-MAX_LOG_CONTRAST, relative))
        ranked.append((gap / TEMPERATURE + tilt, uci, move))
    ranked.sort(key=lambda row: (-row[0], row[1]))
    if rng is None or len(ranked) == 1:
        picked = ranked[0]
    else:
        peak = ranked[0][0]
        picked = rng.choices(ranked, weights=[exp(row[0]-peak) for row in ranked], k=1)[0]
    return MaiaChoice(picked[2], "none", len(ranked), 0, roots)
