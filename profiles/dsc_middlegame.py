"""Bounded, Stockfish-free log tilts for an already eligible ChessDS pool.

These are local style signals, not centipawn estimates or saved engine lines.
The caller decides book bypass and eligibility; this module never adds moves.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import islice
from functools import lru_cache
from math import fsum, isfinite, log1p, tanh
from pathlib import Path
from types import MappingProxyType

import chess
import yaml

from .tal_style import _drops_heavy_piece_elsewhere, _material, _pressure

STYLE_VERSION = "dsc-phase-v2"
# DSC supplies no cp evaluations. Only the probability floor and sacrifice
# preference are portable here. Never compare the policy gap against a cp cutoff.
with (Path(__file__).resolve().parents[1] / "config-tal.yml").open() as stream:
    _brilliant = yaml.safe_load(stream)["brilliant"]
TAL_MIN_PROB = float(_brilliant["min_prob"])
MAX_CANDIDATES = 6
MAX_TILT = .80
MAX_TAL_REPLIES = 8
MAX_OFFER_CAPTURES = 16
_AUDIT_VALUE = {None: 0, chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5,
                chess.QUEEN: 9, chess.KING: 100}
ZONE_WEIGHTS = {chess.QUEEN: 18, chess.ROOK: 12, chess.KNIGHT: 7, chess.BISHOP: 7}
KING_ZONES = tuple(sum(chess.BB_SQUARES[sq] for sq in chess.SQUARES
                       if 0 < chess.square_distance(king, sq) <= 2) for king in chess.SQUARES)


# Style controls only. Never write these into rating, clock or failure policy.
@dataclass(frozen=True)
class ProfileStyle:
    profile: str
    target: int
    control: str
    offer_tilt: float
    max_wdl_drop: float
    weights: Mapping[str, float]
    legacy_weights: Mapping[str, float]
    conditional_enabled: bool = False
    conditional_weights: Mapping[str, float] | None = None


TAL_CONDITIONAL_VERSION = "tal-ordinary-motifs-v1"
TAL_CONDITIONAL_FIELDS = ("check", "capture", "enemy_half", "storm", "lift",
                          "linked", "trade", "quiet_cover", "sustained_pressure")


_FIELDS = {
    "tal": {"initiative_cap", "initiative_gain", "offer_scale"},
    "hiraku": {"king_zone_divisor", "pawn_storm_divisor", "rook_activity_divisor",
               "bishop_activity_divisor", "own_king_safety", "liability_penalty", "gift_penalty"},
}


@lru_cache(maxsize=2)
def profile_config(profile):
    if profile not in _FIELDS:
        raise ValueError(f"Unknown practice profile: {profile!r}")
    filename = "config-tal.yml" if profile == "tal" else "config-hikaru.yml"
    with (Path(__file__).resolve().parents[1] / filename).open() as stream:
        cfg = yaml.safe_load(stream)["chessds_style"]
    def read_weights(key):
        weights = cfg[key]
        if set(weights) != _FIELDS[profile]:
            raise ValueError(f"{filename}: unexpected ChessDS {key}")
        numbers = {k: float(v) for k, v in weights.items()}
        if not all(isfinite(v) and v >= 0 and (not k.endswith("_divisor") or v > 0)
                   for k, v in numbers.items()):
            raise ValueError(f"{filename}: invalid ChessDS {key}")
        return MappingProxyType(numbers)

    expected = (2720, "rapid") if profile == "tal" else (3200, "bullet")
    if (cfg["target"], cfg["control"]) != expected:
        raise ValueError(f"{filename}: max practice target must be {expected}")
    tilt, tolerance = float(cfg["offer_tilt"]), float(cfg["max_wdl_drop"])
    if not isfinite(tilt) or not 0 <= tolerance <= 1:
        raise ValueError(f"{filename}: invalid tilt or value tolerance")
    active, legacy = read_weights("weights"), read_weights("legacy_weights")
    conditional = cfg.get("conditional_prior")
    enabled, coefficients = False, None
    if conditional is not None:
        if profile != "tal" or not isinstance(conditional, dict) or set(conditional) != {"enabled", "coefficients"}:
            raise ValueError(f"{filename}: unexpected conditional style config")
        if type(conditional["enabled"]) is not bool:
            raise ValueError(f"{filename}: invalid conditional enable flag")
        enabled = conditional["enabled"]
        raw = conditional["coefficients"]
        if not isinstance(raw, dict) or set(raw) != set(TAL_CONDITIONAL_FIELDS):
            raise ValueError(f"{filename}: invalid conditional coefficient keys")
        coefficients = {k: float(raw[k]) for k in TAL_CONDITIONAL_FIELDS}
        if not all(isfinite(v) and abs(v) <= (.2 if k == "sustained_pressure" else .35)
                   for k,v in coefficients.items()):
            raise ValueError(f"{filename}: conditional coefficient outside audited bounds")
        if enabled and (active != legacy or tilt != 0.0 or tolerance != .06):
            raise ValueError(f"{filename}: conditional style needs its verified baseline")
        coefficients = MappingProxyType(coefficients)
    return ProfileStyle(profile, *expected, tilt, tolerance, active, legacy, enabled, coefficients)


@dataclass(frozen=True)
class StyleFeatures:
    tal_sacrifice_margin: float = 0
    tal_material_offer: int = 0
    tal_sustained_pressure: int = 0
    hikaru_king_zone: float = 0
    hikaru_pawn_storm: float = 0
    hikaru_rook_activity: float = 0
    hikaru_bishop_activity: float = 0
    # The pre-correction values remain available to A/B reports and callers
    # comparing style features. Explicit overrides are used by selector tests.
    tal_log_weight: float | None = None
    hiraku_log_weight: float | None = None
    geometric_offer: bool = False
    own_king_safety_delta: int = 0
    unsafe: bool = False

    def __post_init__(self):
        for profile in _FIELDS:
            key = profile + "_log_weight"
            if getattr(self, key) is None:
                object.__setattr__(self, key, _weighted_base(profile, self, profile_config(profile).legacy_weights))



@dataclass(frozen=True)
class _HikaruPosition:
    zone: float
    storm: float
    rooks: float
    bishops: float


def _hikaru_position(board, side):
    """Legacy zone/storm/file/pair coefficients, with color-relative rook lifts."""
    king = board.king(not side)
    ring = chess.BB_KING_ATTACKS[king]
    king_file = chess.square_file(king)
    zone = unique = units = 0
    for kind, weight in ZONE_WEIGHTS.items():
        for sq in board.pieces(kind, side):
            distance = chess.square_distance(sq, king)
            if distance <= 2:
                zone += weight * (3 - distance)
                unique |= board.attacks_mask(sq) & board.pin_mask(side, sq) & ring
                units += 1
    if units >= 2:
        zone *= 1 + .20 * unique.bit_count() / ring.bit_count()

    pawns = board.pieces_mask(chess.PAWN, side)
    advanced = {}
    for sq in chess.scan_forward(pawns):
        file = chess.square_file(sq)
        if abs(file - king_file) <= 2:
            rank = chess.square_rank(sq if side else chess.square_mirror(sq))
            advanced[file] = max(rank - 1, advanced.get(file, 0))
    storm = 0.0
    for file, steps in advanced.items():
        connected = steps >= 2 and any(
            advanced.get(other, -10) >= 2 and abs(advanced[other] - steps) <= 1
            for other in (file - 1, file + 1)
        )
        storm += (10 + 5 * steps) * (1.25 if connected else 1)

    rooks = 0.0
    for sq in board.pieces(chess.ROOK, side):
        filemask = chess.BB_FILES[chess.square_file(sq)]
        rank = chess.square_rank(sq if side else chess.square_mirror(sq)) + 1
        if not filemask & pawns:
            rooks += 14 if filemask & board.pawns else 28
        if rank == 2:
            rooks += 22 if board.queens else 28
        elif rank in (3, 5):
            # Use the historical +16 lift weight also for a conventional third-rank lift.
            rooks += 16

    bishops = list(board.pieces(chess.BISHOP, side))
    activity = sum((board.attacks_mask(sq) & board.pin_mask(side, sq) &
                    ~board.occupied_co[side]).bit_count() for sq in bishops)
    return _HikaruPosition(zone, storm, rooks, 30 * (len(bishops) >= 2) + 1.5 * min(18, activity))


def _direct_targets(child, move):
    target = chess.BB_SQUARES[move.to_square]
    if child.ep_square is not None:
        target |= chess.BB_SQUARES[child.ep_square]
    return target


def _unrecovered_material(after_capture, side, landing, original):
    """Best immediate recapture on this square only; not a tactical evaluation."""
    debt = original - _material(after_capture, side)
    if debt <= 0:
        return 0
    for recapture in after_capture.generate_legal_captures(to_mask=chess.BB_SQUARES[landing]):
        after_capture.push(recapture)
        debt = min(debt, original - _material(after_capture, side))
        after_capture.pop()
        if debt <= 0:
            return 0
    return debt


def _tal_features(board, child, move, pressure, original, major_drop):
    """Port the native Tal guard: pressure must survive every tested direct test."""
    side = board.turn
    first, units = _pressure(child, side)
    gain = first - pressure
    if major_drop or gain <= 0 or units < 2:
        return 0, 0, 0.0
    checking = child.is_check()
    target = _direct_targets(child, move)
    replies = list(islice(child.generate_legal_moves() if checking else
                          child.generate_legal_captures(to_mask=target), MAX_TAL_REPLIES + 1))
    if len(replies) > MAX_TAL_REPLIES or (checking and not replies):
        return 0, 0, 0.0
    gift = 0
    for reply in replies:
        captures = child.is_capture(reply)
        is_offer = captures and bool(target & chess.BB_SQUARES[reply.to_square])
        child.push(reply)
        after, supporters = _pressure(child, side)
        gain = min(gain, after - pressure)
        debt = _unrecovered_material(child, side, reply.to_square, original) if captures else 0
        child.pop()
        if gain <= 0 or supporters < 2 or debt > 3:
            return 0, 0, 0.0
        if is_offer:
            gift = max(gift, debt)
    # Margin is material units times sustained pressure units, not centipawns.
    margin = gift * gain * (1.15 if checking else 1.0)
    return gain, gift, margin


def _tal_contacts(board, side):
    king = board.king(not side)
    ring = chess.BB_KING_ATTACKS[king]
    zone = KING_ZONES[king] & ~board.occupied_co[side]
    inner, _ = _pressure(board, side)
    coverage = units = 0
    for origin in chess.scan_forward(board.occupied_co[side] & ~(board.pawns | board.kings)):
        hit = board.attacks_mask(origin) & board.pin_mask(side, origin) & zone
        if hit:
            coverage |= hit
            units += 1
    return inner + (coverage & ~ring).bit_count(), units, bool(coverage & ring)


def _forcing_offer(child, move, original):
    """Credit checks after acceptance even when the attack was already strong.

    Require continuing pressure against every direct acceptance. An existing
    attack need not gain more squares when a defender is deflected.
    """
    side = not child.turn
    captures = list(islice(child.generate_legal_captures(to_mask=_direct_targets(child, move)),
                            MAX_TAL_REPLIES + 1))
    if not captures or len(captures) > MAX_TAL_REPLIES:
        return 0, 0, 0.
    checking = child.is_check()
    margins = []
    for reply in captures:
        child.push(reply)
        try:
            debt = _unrecovered_material(child, side, reply.to_square, original)
            pressure, units = _pressure(child, side)
            if not 0 < debt <= 3 or units < 2 or pressure < 4:
                return 0, 0, 0.
            checks = sum(1 for _ in islice((m for m in child.legal_moves if child.gives_check(m)), 2))
            if not checks:
                return 0, 0, 0.
            sustained = min(3, units) + checks + int(checking)
            margins.append((debt * sustained, debt, sustained))
        finally:
            child.pop()
    margin, gift, gain = min(margins)
    return gain, gift, margin


def _compensated_offer(board, child, move, original):
    """Recognize a newly offered off-square piece only if the attack survives.

    This tests bounded legal captures and direct recaptures, not played lines,
    best replies, or search-based claims about whether a sacrifice is sound.
    """
    side = board.turn
    baseline, _, _ = _tal_contacts(board, side)
    first, units, inner = _tal_contacts(child, side)
    if units < 2 or not inner or first - baseline < 2:
        return 0, 0, 0.0
    replies = list(islice(child.generate_legal_captures(), MAX_OFFER_CAPTURES + 1))
    if len(replies) > MAX_OFFER_CAPTURES:
        return 0, 0, 0.0
    target = _direct_targets(child, move)
    prior = board.copy(stack=False)
    prior.turn, prior.ep_square = not side, None
    best = (0, 0, 0.0)
    for reply in replies:
        direct = bool(target & chess.BB_SQUARES[reply.to_square])
        if not direct and board.is_check():
            continue  # no prior opponent-to-move reference from an existing check
        child.push(reply)
        debt = _unrecovered_material(child, side, reply.to_square, original)
        retained, supporters, active = _tal_contacts(child, side) if 0 < debt <= 3 else (0, 0, False)
        child.pop()
        if direct and debt > 3:
            return 0, 0, 0.0
        if not 0 < debt <= 3 or supporters < 2 or not active or retained < baseline or retained < first - 4:
            continue
        if not direct and prior.is_capture(reply) and prior.is_legal(reply):
            prior.push(reply)
            already_exposed = _unrecovered_material(prior, side, reply.to_square, original)
            prior.pop()
            if already_exposed:
                continue  # avoid credit for an unrelated piece that was already hanging
        gain = min(first - baseline, max(1, retained - baseline))
        margin = debt * gain * (1.15 if child.is_check() else 1.0)
        if margin > best[2]:
            best = (gain, debt, margin)
    return best


def _direct_liability(child, move, side, original):
    targets = _direct_targets(child, move)
    for i, reply in enumerate(child.generate_legal_captures(to_mask=targets)):
        if i >= MAX_TAL_REPLIES:
            return True
        child.push(reply)
        debt = _unrecovered_material(child, side, reply.to_square, original)
        child.pop()
        if debt > 1:
            return True
    return False


def _clamp(value):
    return max(-MAX_TILT, min(MAX_TILT, value))


def move_features(board, moves):
    """Map up to six legal candidate moves to independently testable feature deltas."""
    if board.chess960 or board.uci_variant != "chess" or not board.is_valid():
        raise ValueError("Expected a valid standard chess board")
    sequence = list(islice(moves, MAX_CANDIDATES + 1))
    if len(sequence) > MAX_CANDIDATES:
        raise ValueError("The eligible ChessDS shortlist may contain at most six moves")

    side = board.turn
    old_pressure, _ = _pressure(board, side)
    original = _material(board, side)
    old_attack = _hikaru_position(board, side)
    old_danger, _ = _pressure(board, not side)
    result = {}
    child = board.copy(stack=False)
    for value in sequence:
        move = chess.Move.from_uci(value) if isinstance(value, str) else value
        if not isinstance(move, chess.Move) or not board.is_legal(move):
            raise ValueError("Middlegame style requires legal shortlist moves")
        code = move.uci()
        if code in result:
            raise ValueError("A ChessDS shortlist must not contain duplicate moves")
        # Match tools.style_audit.features()["offer"], including pinned attackers.
        # This is geometric, not the Tal tactical gift or a judged blunder.
        moved = board.piece_type_at(move.from_square)
        cost = _AUDIT_VALUE[board.piece_type_at(move.to_square)]
        child.push(move)
        offer = (board.fullmove_number >= 9 and moved != chess.KING and
                 any(_AUDIT_VALUE[moved] - cost > _AUDIT_VALUE[child.piece_type_at(sq)]
                     for sq in child.attackers(not side, move.to_square)))
        terminal = (child.is_insufficient_material() or child.halfmove_clock >= 150 or
                    not any(child.generate_legal_moves()))
        if terminal:
            result[code] = StyleFeatures()
            child.pop()
            continue

        new_attack = _hikaru_position(child, side)
        zone = new_attack.zone - old_attack.zone
        storm = new_attack.storm - old_attack.storm
        rooks = new_attack.rooks - old_attack.rooks
        bishops = new_attack.bishops - old_attack.bishops
        major_drop = _drops_heavy_piece_elsewhere(board, child, move)
        gain, gift, margin = _tal_features(board, child, move, old_pressure, original, major_drop)
        if not gift and not major_drop:
            defended, offered, margin = _compensated_offer(board, child, move, original)
            gain, gift = max(gain, defended), offered
        if not gift and not major_drop:
            sustained, gift, margin = _forcing_offer(child, move, original)
            gain = max(gain, sustained)
        danger, _ = _pressure(child, not side)
        result[code] = StyleFeatures(
            margin, gift, gain, zone, storm, rooks, bishops, geometric_offer=bool(offer),
            own_king_safety_delta=max(-4, min(4, old_danger - danger)),
            unsafe=bool(major_drop or _direct_liability(child, move, side, original)),
        )
        child.pop()
    return result


def _weighted_base(profile, detail, w):
    if profile == "tal":
        initiative = min(w["initiative_cap"], w["initiative_gain"] * detail.tal_sustained_pressure)
        offer = w["offer_scale"] * log1p(detail.tal_sacrifice_margin)
        return _clamp(log1p(initiative + offer))
    score = (detail.hikaru_king_zone / w["king_zone_divisor"] +
             detail.hikaru_pawn_storm / w["pawn_storm_divisor"] +
             detail.hikaru_rook_activity / w["rook_activity_divisor"] +
             detail.hikaru_bishop_activity / w["bishop_activity_divisor"] +
             w["own_king_safety"] * detail.own_king_safety_delta)
    if detail.unsafe:
        score = min(0, score) - w["liability_penalty"]
    else:
        score -= w["gift_penalty"] * detail.tal_material_offer
    return _clamp(score)


def style_score(profile, detail, *, target=None, control=None, weights=None):
    """Bounded feature log tilt; apply the archive correction only at the two fixed presets."""
    cfg = profile_config(profile) if weights is None else weights
    if profile not in _FIELDS or cfg.profile != profile:
        raise ValueError("Mismatched practice style profile")
    base = detail.tal_log_weight if profile == "tal" else detail.hiraku_log_weight
    if (target, control) != (cfg.target, cfg.control):
        return base
    if cfg.weights != cfg.legacy_weights:
        base = _weighted_base(profile, detail, cfg.weights)
    return _clamp(base + cfg.offer_tilt) if detail.geometric_offer else base


def tal_conditional_weight(board, uci, detail, base, config):
    """Fixed-pool Tal ordinary-move correction from the historical conditional fit.

    These are the non-offer feature definitions audited on shared positions.
    A native compensated-gift score is never touched, and a geometrically unsafe
    candidate never receives a positive correction. No new engine or model call.
    """
    if not config.conditional_enabled or config.conditional_weights is None or detail.tal_material_offer:
        return base
    move = chess.Move.from_uci(uci)
    side = board.turn
    src, dst = move.from_square, move.to_square
    moving = board.piece_type_at(src)
    cost, value = _AUDIT_VALUE[board.piece_type_at(dst)], _AUDIT_VALUE[moving]
    after = board.copy(stack=False)
    after.push(move)
    rank = chess.square_rank(dst) if side else 7-chess.square_rank(dst)
    capture, check = board.is_capture(move), board.gives_check(move)
    extra = after.attacks(dst) - board.attacks(src)
    values = (check, capture, moving not in (chess.PAWN, chess.KING) and rank >= 4,
              moving == chess.PAWN and chess.square_file(dst) >= 5 and rank >= 3,
              moving == chess.ROOK and chess.square_rank(src) == (0 if side else 7) and rank in (2,3),
              moving == chess.PAWN and bool(after.attackers(side,dst) & after.pawns),
              capture and cost >= 3 and cost == value,
              not check and not capture and bool(extra & chess.SquareSet(board.occupied_co[side] & ~board.pawns)),
              tanh(detail.tal_sustained_pressure/4.0))
    delta = max(-.35, min(.35, fsum(config.conditional_weights[k]*v
                                    for k,v in zip(TAL_CONDITIONAL_FIELDS,values))))
    if detail.unsafe:
        delta = min(0.,delta)
    return _clamp(base+delta)


def style_log_weights(board, profile, moves, *, target=None, control=None):
    """Return natural-log multipliers over exactly the caller's existing pool."""
    if profile not in _FIELDS:
        raise ValueError("Unknown profile")
    return {uci: style_score(profile, features, target=target, control=control)
            for uci, features in move_features(board, moves).items()}
