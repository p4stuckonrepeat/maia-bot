"""Local Maia profiles for completed positions or solo practice.

An unrestricted Stockfish pass finds a reference root. One restricted pass
reviews it alongside Maia's shortlist. The finite search is a guardrail, not
a guarantee against every tactical error.
"""
import argparse
import asyncio
import json
import os
import random
import shutil
import time
from dataclasses import dataclass

import chess
import chess.engine

from .hikaru_style import hikaru_bonus
from .profile_first import Choice, MAX_ROOTS, MATE_BAND, MATE_SCALE, choose, shortlist
from .tal_style import tal_bonus

BONUSES = {"tal": tal_bonus, "hiraku": hikaru_bonus}
CP_BUDGET = {"tal": 75, "hiraku": 40}  # Provisional; not calibrated ratings.
INFO = chess.engine.INFO_BASIC | chess.engine.INFO_SCORE | chess.engine.INFO_PV


@dataclass(frozen=True)
class OfflineResult:
    choice: Choice
    raw_move: chess.Move
    reference_move: chess.Move
    shortlist: tuple[chess.Move, ...]
    elapsed_ms: float
    maia_ms: float
    search_ms: float
    search_calls: int
    reviewed_roots: int
    guard_reason: str | None


def stockfish_path():
    for path in (os.getenv("STOCKFISH"), shutil.which("stockfish"), "/usr/games/stockfish"):
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
        if path and (resolved := shutil.which(path)):
            return resolved
    return None


def _line(board, info):
    pv = info.get("pv")
    score = info.get("score")
    # A bound or a missing PV is not a comparable score.
    if (not pv or not board.is_legal(pv[0]) or score is None
            or info.get("upperbound") or info.get("lowerbound")):
        return None
    cp = score.pov(board.turn).score(mate_score=MATE_SCALE)
    return (tuple(pv), cp) if cp is not None else None


class StockfishReview:
    """Collect exact, comparable lines from a completed MultiPV depth."""
    def __init__(self, path):
        self.loop = asyncio.Runner()
        self.transport = self.protocol = None
        try:
            self.loop.run(self._start(path))
        except BaseException:
            self.close()
            raise

    async def _start(self, path):
        self.transport, self.protocol = await asyncio.wait_for(
            chess.engine.popen_uci(path), timeout=5.0
        )
        await asyncio.wait_for(self.protocol.configure(
            {"Threads": 1, "Hash": 16, "UCI_LimitStrength": False}
        ), timeout=5.0)

    def review(self, board, ms, roots=None):
        return self.loop.run(self._bounded_review(board, ms, roots))

    async def _bounded_review(self, board, ms, roots):
        try:
            return await asyncio.wait_for(self._collect(board, ms, roots),
                                          timeout=5.0 + ms / 1000)
        except TimeoutError:
            self.transport.close()
            raise

    async def _collect(self, board, ms, roots):
        target = set(roots) if roots else None
        limit = chess.engine.Limit(time=ms / 1000)
        depths = {}
        analysis = await self.protocol.analysis(
            board, limit, root_moves=roots, multipv=len(roots) if roots else None, info=INFO
        )
        with analysis:
            async for info in analysis:
                depth = info.get("depth")
                line = _line(board, info)
                if line is None or depth is None:
                    continue
                move = line[0][0]
                if target is None:
                    depths[depth] = {move: line}
                elif move in target:
                    depths.setdefault(depth, {})[move] = line
        complete = [d for d, lines in depths.items()
                    if target is None or set(lines) == target]
        return depths[max(complete)] if complete else {}

    def close(self):
        async def shutdown():
            if self.transport is not None:
                try:
                    if self.protocol is not None:
                        await asyncio.wait_for(self.protocol.quit(), timeout=2.0)
                except (chess.engine.EngineError, OSError, TimeoutError):
                    pass
                finally:
                    self.transport.close()

        try:
            self.loop.run(shutdown())
        finally:
            self.loop.close()


class OfflineProfiles:
    """Sequential runner. Retain one instance for a local session or audit."""

    def __init__(self, stockfish=None, root_count=6, reference_ms=40,
                 candidate_ms=80, policy=None, engine=None):
        if type(root_count) is not int or not 1 <= root_count <= MAX_ROOTS:
            raise ValueError(f"root_count must be an integer from 1 to {MAX_ROOTS}")
        if any(type(ms) is not int or not 1 <= ms <= 5_000
               for ms in (reference_ms, candidate_ms)):
            raise ValueError("Search budgets must be integer milliseconds from 1 to 5000")
        self.stockfish = stockfish
        self.root_count = root_count
        self.reference_ms = reference_ms
        self.candidate_ms = candidate_ms
        self.policy = policy
        self.engine = engine
        self._own_engine = engine is None

    def __enter__(self):
        if self.policy is None:
            from .policy import Policy
            self.policy = Policy()
        if self.engine is None:
            path = self.stockfish or stockfish_path()
            if path is None:
                raise RuntimeError("Stockfish missing; pass --stockfish or set STOCKFISH")
            self.engine = StockfishReview(path)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self._own_engine and self.engine is not None:
            engine, self.engine = self.engine, None
            engine.close()

    def pick(self, board, profile, *, rng=None):
        if self.engine is None or self.policy is None:
            raise RuntimeError("Use OfflineProfiles as a context manager")
        if profile not in BONUSES:
            raise ValueError("Unknown profile: use tal or hiraku")
        if not board.is_valid() or board.is_game_over() or board.chess960:
            raise ValueError("Expected a valid, unfinished standard chess position")

        t0 = time.perf_counter()
        logp = self.policy.logits(profile, board.fen())
        roots = shortlist(board, logp, size=self.root_count)
        if not roots:
            raise RuntimeError("Maia returned no eligible moves")
        t1 = time.perf_counter()

        anchor = next(iter(self.engine.review(board, self.reference_ms).values()), None)
        if anchor is None:
            raise RuntimeError("Stockfish did not return a scored unrestricted root")
        anchor_move = anchor[0][0]
        review_roots = tuple(dict.fromkeys((*roots, anchor_move)))
        reviewed = {anchor_move: anchor}
        calls, guard = 1, None
        candidates = [anchor]
        if len(review_roots) > 1:
            calls += 1
            reviewed = self.engine.review(board, self.candidate_ms, review_roots)
            if set(reviewed) != set(review_roots):
                candidates = []
                guard = "incomplete_root_review"
            elif anchor[1] >= MATE_BAND and reviewed[anchor_move][1] < anchor[1]:
                candidates = []
                guard = "preserve_unrestricted_mate"
            else:
                anchor = reviewed[anchor_move]
                candidates = [reviewed[move] for move in roots]
        t2 = time.perf_counter()

        choice = choose(board, logp, candidates, reference=anchor,
                        bonus=BONUSES[profile], cp_budget=CP_BUDGET[profile], rng=rng)
        if choice.source == "engine_guard" and guard is None:
            guard = "no_safe_maia_candidate"
        return OfflineResult(
            choice, roots[0], anchor_move, roots, (time.perf_counter() - t0) * 1000,
            (t1 - t0) * 1000, (t2 - t1) * 1000, calls, len(reviewed), guard
        )


def result_dict(result, profile):
    choice = result.choice
    return {
        "personality": profile,
        "uci": choice.move.uci(),
        "raw_uci": result.raw_move.uci(),
        "reference_uci": result.reference_move.uci(),
        "pv": [move.uci() for move in choice.pv],
        "source": choice.source,
        "cp": choice.cp,
        "delta_cp": choice.delta_cp,
        "safe_count": choice.safe_count,
        "shortlist": [move.uci() for move in result.shortlist],
        "search_calls": result.search_calls,
        "reviewed_roots": result.reviewed_roots,
        "guard_reason": result.guard_reason,
        "timing": {"maia_ms": result.maia_ms, "search_ms": result.search_ms,
                   "elapsed_ms": result.elapsed_ms},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=tuple(BONUSES))
    parser.add_argument("fen", nargs="?", default=chess.STARTING_FEN)
    parser.add_argument("--stockfish", help="Path to a local Stockfish executable")
    parser.add_argument("--seed", type=int, help="Set the Maia sampling seed")
    args = parser.parse_args()
    rng = None if args.seed is None else random.Random(args.seed)
    with OfflineProfiles(stockfish=args.stockfish) as runner:
        result = runner.pick(chess.Board(args.fen), args.profile, rng=rng)
    print(json.dumps(result_dict(result, args.profile)))


if __name__ == "__main__":
    main()
