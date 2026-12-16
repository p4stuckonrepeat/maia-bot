"""Sampler and independent Hiraku evaluation diagnostics."""
import json
import math

import chess

from bot.engine import Guard
from bot.style import _king_pressure
from profiles.policy import CONFIG, ROOT

GUARD = Guard.__new__(Guard)  # Only reuse board predicates, no second engine.
GUARD._motifs = json.loads((ROOT / "tal/tal-motifs.json").read_text())["favourite_sacrifices"]
ZONE = {chess.QUEEN: 18, chess.ROOK: 12, chess.KNIGHT: 7, chess.BISHOP: 7}


def zone(board, side, experiment=False):
    king = board.king(not side)
    ring = chess.BB_KING_ATTACKS[king]
    total = unique = count = 0
    for kind, weight in ZONE.items():
        for sq in board.pieces(kind, side):
            d = chess.square_distance(sq, king)
            if d <= 2:
                total += weight * (3 - d)
                unique |= board.attacks_mask(sq) & ring
                count += 1
    if experiment and count >= 2:
        total *= 1 + .20 * unique.bit_count() / ring.bit_count()
    return total


def attack(board, side, experiment=False):
    """Shadow evaluation. Ranks here use human 1..8 numbering."""
    score = zone(board, side, experiment)
    enemy_file = chess.square_file(board.king(not side))
    pawns = board.pieces(chess.PAWN, side)
    advanced = {}
    for sq in pawns:
        file = chess.square_file(sq)
        if abs(file - enemy_file) <= 2:
            rank = chess.square_rank(sq if side else chess.square_mirror(sq))
            advanced[file] = max(rank - 1, advanced.get(file, 0))
    for file, steps in advanced.items():
        connected = steps >= 2 and any(advanced.get(f, -10) >= 2 and
                                      abs(advanced[f] - steps) <= 1 for f in (file-1, file+1))
        score += (10 + 5 * steps) * (1.25 if experiment and connected else 1)
    for sq in board.pieces(chess.ROOK, side):
        file_mask = chess.BB_FILES[chess.square_file(sq)]
        if not file_mask & int(pawns):
            score += 14 if file_mask & board.pawns else 28
        rank = chess.square_rank(sq) + 1
        if rank == (5 if side else 2):
            score += 16
        if rank == (2 if side else 5):
            score += 28 if experiment and not board.queens else 22
    return score + 30 * (len(board.pieces(chess.BISHOP, side)) >= 2)


def evaluation(board, side, material_cp, experiment=False):
    diff = attack(board, side, experiment) - attack(board, not side, experiment)
    t = min(1, max(0, diff / 400))
    mat, atk = 1 - .4*t, .8 + .9*t
    if diff > 100 and material_cp < -100:
        mat *= .7
        atk *= 1.15
    if diff > 150 and board.pieces(chess.QUEEN, side):
        atk *= 1.15 if board.pieces(chess.QUEEN, not side) else 1.25
    return mat * material_cp + atk * diff


def tal_factor(board, pv, cp, best, logp, experiment):
    cfg = CONFIG["tal"]["brilliant"]
    move, replies = pv[0], pv[1:3]
    side = board.turn
    if (not cfg["enabled"] or math.exp(logp) < cfg["min_prob"]
            or not cfg["min_now_cp"] <= best <= cfg["max_eval_cp"]
            or not GUARD.sacrifice(board, move, replies)):
        return 0
    if cp >= cfg["min_eval_cp"]:
        scale = cfg["chance"]
    elif (cfg["speculative"] and cp >= cfg["spec_min_eval_cp"]
          and (GUARD.attacking(board, move) or
               (cfg["tal_motifs"] and GUARD.tal_motif(board, move, cfg)))):
        scale = cfg["spec_chance"]
    else:
        return 0
    b = board.copy(stack=False)
    b.push(move)
    pressure = _king_pressure(b, side)
    checks = int(b.is_check())
    for reply in replies:
        b.push(reply)
        checks += int(b.turn != side and b.is_check())
    lost_pawns = GUARD.material(board, side) - GUARD.material(b, side)
    if experiment:
        near = sum(chess.square_distance(sq, b.king(not side)) <= 2
                   for kind in ZONE for sq in b.pieces(kind, side))
        pressure += checks + near
    # One ring contact represents one pressure unit (100 attack points).
    return lost_pawns * pressure * scale


def distribution(board, lines, policy, profile, version):
    side = board.turn
    experiment = version == "astral-v1"
    best = max(cp for _, cp in lines)
    temp = CONFIG[profile]["maia"]["temperature"] if profile == "tal" else 1.
    logits = {}
    for pv, cp in lines:
        move = pv[0].uci()
        if profile == "tal":
            bonus = tal_factor(board, pv, cp, best, policy[move], experiment)
        else:
            child = board.copy(stack=False)
            child.push(pv[0])
            bonus = .15 * zone(child, side, experiment)
        logits[move] = policy[move] / temp + math.log1p(bonus)
    peak = max(logits.values())
    weights = {m: math.exp(v - peak) for m, v in logits.items()}
    mass = sum(weights.values())
    return {m: w / mass for m, w in weights.items()}


def ring_pressure(board, side):
    king = board.king(not side)
    return sum(len(board.attackers(side, sq))
               for sq in chess.SquareSet(chess.BB_KING_ATTACKS[king]))


def profile_bonus(board, pv, cp, profile):
    """Log-weight adjustment among moves already inside the engine's safety margin."""
    side = board.turn
    move = pv[0]
    child = board.copy(stack=False)
    child.push(move)
    checks = child.is_check()
    if profile == "tal":
        pressure = ring_pressure(child, side) - ring_pressure(board, side)
        initiative = min(3, max(0, pressure)) * .42 + .65 * checks
        if len(pv) >= 3 and cp >= -45 and GUARD.sacrifice(board, move, pv[1:3]):
            # Only reward material offers with attacking compensation.
            if initiative or GUARD.attacking(board, move):
                initiative += 1.65
        return initiative

    # Reward new threats to loose pieces, forks and reductions in king danger.
    def targets(pos):
        return {sq for sq in chess.SquareSet(pos.occupied_co[not side] & ~pos.pawns & ~pos.kings)
                if pos.is_attacked_by(side, sq) and not pos.is_attacked_by(not side, sq)}

    attacks = child.attacks(move.to_square) & child.occupied_co[not side] & ~child.pawns
    relief = ring_pressure(board, not side) - ring_pressure(child, not side)
    tactics = .65 * bool(targets(child) - targets(board)) + .85 * (len(attacks) >= 2)
    return tactics + .35 * checks + .32 * max(-2, min(3, relief))


def style_weights(board, lines, policy, profile):
    best = max(cp for _, cp in lines)
    endgame = profile == "hiraku" and not board.queens and (
        board.occupied & ~board.pawns & ~board.kings).bit_count() <= 4
    weights = {}
    for pv, cp in lines:
        move = pv[0].uci()
        gap = best - cp
        if endgame and gap:
            continue
        bonus = profile_bonus(board, pv, cp, profile)
        scale = 17 if profile == "tal" else 10
        weights[move] = .85 * policy[move] + bonus - gap / scale
    peak = max(weights.values())
    return {move: math.exp(value - peak) for move, value in weights.items()}
