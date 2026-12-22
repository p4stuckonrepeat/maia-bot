"""Bounded historical opening adaptation for ChessDS practice.

Uses frozen per-player opening counts. Beyond verified book evidence, the
shared DSC scores are unchanged. No player-specific weights or engine search.
"""
from dataclasses import dataclass
from functools import lru_cache
import json
from math import exp, isfinite, log
from pathlib import Path

_PROFILES = {"tal": "tal", "hiraku": "hikaru"}
_ROOT = Path(__file__).resolve().parents[1]
_MIN_OBSERVATIONS = 8
_MAX_BOOK_PLY = 24
_MIN_RELATIVE_MASS = 0.03
_MAX_MIX = 0.50
_PRIOR_OBSERVATIONS = 32


@dataclass(frozen=True)
class OpeningEvidence:
    source: str = "dsc-base"
    observations: int = 0
    weight: float = 0.0


@lru_cache(maxsize=2)
def load_opening_book(profile):
    with (_ROOT / f"book-{_PROFILES[profile]}.json").open(encoding="utf-8") as file:
        return json.load(file)


def adapt_opening(board, profile, log_priors, *, books=None):
    """Return scores and explicit evidence; off book every score is unchanged."""
    if profile not in _PROFILES:
        raise ValueError("Expected tal or hiraku")
    legal = {move.uci() for move in board.legal_moves}
    if not legal or set(log_priors) != legal or not all(map(isfinite, log_priors.values())):
        raise ValueError("DSC must supply finite scores for exactly all legal moves")
    if board.chess960 or board.uci_variant != "chess" or not board.is_valid() or board.is_game_over():
        raise ValueError("Expected a valid, unfinished standard chess position")
    if board.ply() >= _MAX_BOOK_PLY:
        return log_priors, OpeningEvidence()
    color = "white" if board.turn else "black"
    four_fields = board.fen().rsplit(" ", 2)[0]
    table = (load_opening_book(profile) if books is None else books[profile])[color]
    counts = table.get(four_fields, {})
    if not isinstance(counts, dict):
        raise ValueError("Unexpected historical opening book format")
    anchor = max(log_priors.values())
    relative = {uci: exp(score - anchor) for uci, score in log_priors.items()}
    usable = {uci: n for uci, n in counts.items()
              if uci in legal and type(n) is int and n > 0
              and relative[uci] >= _MIN_RELATIVE_MASS}
    support = sum(usable.values())
    if support < _MIN_OBSERVATIONS:
        return log_priors, OpeningEvidence()
    normalization = sum(relative.values())
    weight = min(_MAX_MIX, support / (support + _PRIOR_OBSERVATIONS))
    prior_scale = log(1 - weight) - log(normalization)
    adapted = {}
    for uci, score in log_priors.items():
        prior_log = (score - anchor) + prior_scale
        if uci in usable:
            historical_log = log(weight) + log(usable[uci]) - log(support)
            top = max(prior_log, historical_log)
            adapted[uci] = top + log(exp(prior_log - top) + exp(historical_log - top))
        else:
            adapted[uci] = prior_log
    return adapted, OpeningEvidence("dsc-historical-opening", support, weight)

@lru_cache(maxsize=1)
def fallback_book() -> dict:
    """CC0 Lichess opening prefixes. See tools/build_opening_fallback.py."""
    return json.loads(Path(__file__).with_name("opening-fallback.json").read_text())


def recorded_choices(board, profile: str) -> dict[str, int]:
    """Accept even sparse archive branches, but only on the exact legal position."""
    if board.ply() >= _MAX_BOOK_PLY:
        return {}
    color = "white" if board.turn else "black"
    key = board.fen().rsplit(" ", 2)[0]
    counts = load_opening_book(profile)[color].get(key) or fallback_book().get(key, {})
    return {m.uci(): counts[m.uci()] for m in board.legal_moves if counts.get(m.uci(), 0) > 0}
