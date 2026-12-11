"""Small preferences among plausible moves from the native Tal policy."""
import math

import chess

from tal.v10_style import BASE_FEATURES, VALUES, features, phase


# Logit cap, shortlist size, and weights for development, pressure,
# piece coordination, and king safety. Longer modes defer more to search.
MODE_STYLE = {
    "bullet": (.12, 3, (1.0, .35, .15, .55)),
    "blitz": (.18, 4, (.70, .90, .35, .60)),
    "rapid": (.15, 4, (.55, 1.0, .70, .80)),
    "classical": (.10, 4, (.45, .80, 1.0, 1.0)),
}


def coordinated_threat(board, move):
    """Detect a new threat to the same target from two different pieces."""
    if board.is_castling(move) or board.gives_check(move):
        return 0.
    side = board.turn
    child = board.copy(stack=False)
    child.push(move)
    moved_piece = child.piece_type_at(move.to_square)
    for target in child.attacks(move.to_square) & child.occupied_co[not side]:
        victim = child.piece_type_at(target)
        if VALUES[victim] < max(3, VALUES[moved_piece]):
            continue
        if target in board.attacks(move.from_square):
            continue
        if len(child.attackers(side, target)) >= 2:
            return 1.
    return 0.


def initiative_policy(board, probabilities, mode, root_scores):
    """Prefer initiative on close calls, with stricter evidence in longer games."""
    cap, size, weights = MODE_STYLE[mode]
    ordered = sorted((u for u, p in probabilities.items() if p > 0),
                     key=lambda u: (-probabilities[u], u))
    if len(ordered) < 2:
        return probabilities
    best = ordered[0]
    floor = probabilities[best] * math.exp(-cap)
    candidates = [u for u in ordered[:size] if probabilities[u] >= floor]
    if mode in ("rapid", "classical"):
        # Don't promote an unsearched move or override a clear search preference.
        if best not in root_scores:
            return probabilities
        tolerance = .04 if mode == "rapid" else .02
        candidates = [u for u in candidates if u in root_scores
                      and root_scores[u] >= root_scores[best] - tolerance]
    if len(candidates) < 2:
        return probabilities

    active = phase(board)
    offset = ("opening", "middle", "ending").index(active) * len(BASE_FEATURES)
    adjusted = dict(probabilities)
    for uci in candidates:
        row = features(board, chess.Move.from_uci(uci))
        move = dict(zip(BASE_FEATURES, row[offset:offset + len(BASE_FEATURES)], strict=True))
        development = .7 * move["development"] + .3 * move["centralization"]
        pressure = (move["pressure_gain"] + move["king_ring_coverage"]) / 2
        coordination = (move["support_previous_piece"] + move["rook_activity"]) / 2
        safety = (move["defense_relief"] + move["king_shield"]) / 2
        if active == "ending":
            pressure *= .25
        if board.is_check():
            pressure = 0.
        # Pressure alone should not reward leaving a piece en prise.
        score = sum(w * v for w, v in zip(weights, (development, pressure, coordination, safety), strict=True))
        if mode != "bullet" and active == "middle" and not board.is_check() and not move["material_offer"]:
            score += .25 * coordinated_threat(board, chess.Move.from_uci(uci))
        score -= move["material_offer"]
        adjusted[uci] *= math.exp(max(0., min(cap, score * cap)))
    total = sum(adjusted.values())
    return {u: p / total for u, p in adjusted.items()}
