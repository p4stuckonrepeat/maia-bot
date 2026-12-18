"""Run Tal or Hikaru locally using Maia checkpoints and board rules only."""
import argparse
import json
import os
import random
import time
from dataclasses import dataclass

import chess

from .hikaru_style import hikaru_bonus
from .history import history_for_board, replay_position
from .maia_guard import MAX_ROOTS, MaiaChoice, choose_maia
from .tal_style import tal_native_bonus
from .signature import choose_signature, contrast_needed, signature_roots


def hikaru_native_bonus(board, move):
    return hikaru_bonus(board, (move,))


BONUSES = {"tal": tal_native_bonus, "hiraku": hikaru_native_bonus}
# Only a soft direct-capture penalty. Leave Tal room to make material offers.
MATERIAL_WEIGHTS = {"tal": .06, "hiraku": .22}
SELECTOR = "maia-native-v1"
MODES = ("signature", "raw", "coached")


@dataclass(frozen=True)
class PracticeResult:
    choice: MaiaChoice
    elapsed_ms: float
    maia_ms: float
    guard_ms: float
    history_plies: int
    mode: str
    contrasted: bool
    search_calls: int = 0

    @property
    def raw_move(self):
        return self.choice.shortlist[0]

    @property
    def shortlist(self):
        return self.choice.shortlist

    @property
    def guard_reason(self):
        return None if self.choice.guard == "none" else self.choice.guard


class PracticeProfiles:
    """Sequential Maia-only selector shared by the CLI and local HTTP app."""

    def __init__(self, policy=None, root_count=6):
        if type(root_count) is not int or not 1 <= root_count <= MAX_ROOTS:
            raise ValueError(f"root_count must be an integer from 1 to {MAX_ROOTS}")
        self.policy = policy
        self.root_count = root_count

    def __enter__(self):
        if self.policy is None:
            from .policy import Policy
            self.policy = Policy(resident_fp32=os.getenv("MAIA_RESIDENT_FP32") == "1")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        pass

    def pick(self, board, profile, *, rng=None, mode="signature"):
        if self.policy is None:
            raise RuntimeError("Use PracticeProfiles as a context manager")
        if profile not in BONUSES:
            raise ValueError("Unknown profile: use tal or hiraku")
        if board.chess960 or board.uci_variant != "chess" or not board.is_valid() or board.is_game_over():
            raise ValueError("Expected a valid, unfinished standard chess position")
        if mode not in MODES:
            raise ValueError("Unknown personality mode")
        t0 = time.perf_counter()
        history = history_for_board(board) if board.move_stack else None
        logp = self.policy.logits(profile, board.fen(), history=history, use_opening_cache=False)
        other = None
        if mode != "coached":
            roots = signature_roots(board, logp, self.root_count)
            if mode == "signature" and contrast_needed(roots, logp, rng is not None):
                peer = "hiraku" if profile == "tal" else "tal"
                other = self.policy.logits(peer, board.fen(), history=history, use_opening_cache=False)
        t1 = time.perf_counter()
        if mode == "coached":
            choice = choose_maia(board, logp, bonus=BONUSES[profile], rng=rng,
                                 shortlist_size=self.root_count, material_weight=MATERIAL_WEIGHTS[profile])
        else:
            choice = choose_signature(roots, logp, other, rng=rng)
        t2 = time.perf_counter()
        return PracticeResult(choice, 1000 * (t2-t0), 1000 * (t1-t0),
                              1000 * (t2-t1), len(history[1]) if history else 0,
                              mode, other is not None)


def result_dict(result, profile):
    choice = result.choice
    return {
        "personality": profile,
        "selector": SELECTOR,
        "mode": result.mode,
        "contrasted": result.contrasted,
        "uci": choice.move.uci(),
        "raw_uci": result.raw_move.uci(),
        "reference_uci": None,
        "pv": [move.uci() for move in choice.pv],
        "source": choice.source,
        "cp": None,
        "delta_cp": None,
        "safe_count": choice.safe_count if result.mode == "coached" else None,
        "eligible_count": choice.safe_count,
        "shortlist": [move.uci() for move in result.shortlist],
        "search_calls": result.search_calls,
        "reviewed_roots": 0,
        "checked_roots": choice.checked_roots,
        "history_plies": result.history_plies,
        "guard_reason": result.guard_reason,
        "timing": {"maia_ms": result.maia_ms, "selection_ms": result.guard_ms,
                   "guard_ms": result.guard_ms if result.mode == "coached" else None,
                   "search_ms": 0.0, "elapsed_ms": result.elapsed_ms},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=tuple(BONUSES))
    parser.add_argument("fen", nargs="?", default=chess.STARTING_FEN)
    parser.add_argument("--move", action="append", default=[],
                        help="Replay one UCI move from the supplied starting FEN; repeatable")
    parser.add_argument("--seed", type=int, help="Enable seeded Maia sampling")
    parser.add_argument("--mode", choices=MODES, default="signature")
    args = parser.parse_args()
    rng = None if args.seed is None else random.Random(args.seed)
    try:
        board = replay_position(args.fen, args.move)
        with PracticeProfiles() as runner:
            data = result_dict(runner.pick(board, args.profile, rng=rng, mode=args.mode), args.profile)
            data["model"] = runner.policy.filename(args.profile)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(data, allow_nan=False))


if __name__ == "__main__":
    main()
