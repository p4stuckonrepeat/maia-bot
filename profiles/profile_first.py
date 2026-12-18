"""Pure Maia-first selection. Engine evaluations gate, not rank, eligible moves."""
from dataclasses import dataclass
from math import exp, isfinite
from random import Random
from typing import Callable, Iterable, Literal, Mapping, Sequence

import chess

MATE_BAND = 90_000
MATE_SCALE = 100_000
MAX_ROOTS = 12
Line = tuple[Sequence[chess.Move], int]
PV = tuple[chess.Move, ...]
Bonus = Callable[[chess.Board, PV, int], float]


@dataclass(frozen=True)
class Choice:
    move: chess.Move
    pv: PV
    cp: int
    delta_cp: int
    source: Literal["maia", "engine_guard"]
    safe_count: int


def shortlist(board: chess.Board, logp: Mapping[str, float], *, size: int = 6) -> PV:
    """Return at most size distinct legal Maia roots; break exact ties by UCI."""
    if type(size) is not int or not 1 <= size <= MAX_ROOTS:
        raise ValueError(f"shortlist size must be an integer in [1, {MAX_ROOTS}]")
    scored = []
    for move in board.legal_moves:
        uci = move.uci()
        prior = logp.get(uci)
        if prior is not None and isfinite(prior):
            scored.append((-prior, uci, move))
    scored.sort(key=lambda entry: (entry[0], entry[1]))
    return tuple(entry[2] for entry in scored[:size])


def _checked_line(board: chess.Board, line: Line) -> tuple[PV, int]:
    raw_pv, cp = line
    pv = tuple(raw_pv)
    if not pv or type(cp) is not int or abs(cp) > MATE_SCALE:
        raise ValueError("nonempty PV and mover-side engine score required")
    after = board.copy(stack=False)
    for move in pv:
        if not after.is_legal(move):
            raise ValueError("illegal move in engine PV")
        after.push(move)
    return pv, cp


def _safe(best: int, cp: int, budget: float) -> bool:
    if abs(best) >= MATE_BAND:
        return cp == best
    return cp > -MATE_BAND and best - cp <= budget


def choose(board: chess.Board, logp: Mapping[str, float], lines: Iterable[Line], *,
           reference: Line, bonus: Bonus, cp_budget: float,
           temperature: float = 1.0, rng: Random | None = None) -> Choice:
    """Pick from already evaluated Maia roots or label an explicit engine guard.

    Scores must be comparable mover-side integers, with mate encoded via
    score(mate_score=100000). Missing roots cannot be selected. With rng=None
    the highest adjusted prior wins, breaking ties by UCI.
    """
    if not isfinite(cp_budget) or not 0 <= cp_budget < MATE_BAND:
        raise ValueError("invalid centipawn budget")
    if not isfinite(temperature) or temperature <= 0:
        raise ValueError("temperature must be finite and positive")
    reference_pv, reference_cp = _checked_line(board, reference)
    prepared = []
    seen = set()
    for line in lines:
        pv, cp = _checked_line(board, line)
        uci = pv[0].uci()
        prior = logp.get(uci)
        if uci in seen or prior is None or not isfinite(prior):
            raise ValueError("each ranked root needs one finite Maia prior and engine line")
        seen.add(uci)
        prepared.append((pv, cp, prior, uci))
    best = max(reference_cp, max((row[1] for row in prepared), default=reference_cp))
    ranked = []
    for pv, cp, prior, uci in prepared:
        if _safe(best, cp, cp_budget):
            value = prior / temperature + bonus(board.copy(stack=False), pv, cp)
            if not isfinite(value):
                raise ValueError("non-finite profile rank")
            ranked.append((value, uci, pv, cp))
    if not ranked:
        return Choice(reference_pv[0], reference_pv, reference_cp, best - reference_cp,
                      "engine_guard", 0)
    ranked.sort(key=lambda row: (-row[0], row[1]))
    if rng is None or len(ranked) == 1:
        _, _, pv, cp = ranked[0]
    else:
        peak = ranked[0][0]
        _, _, pv, cp = rng.choices(ranked, weights=[exp(row[0] - peak) for row in ranked], k=1)[0]
    return Choice(pv[0], pv, cp, best - cp, "maia", len(ranked))
