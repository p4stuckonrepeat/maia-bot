"""Run from the root with PYTHONPATH=.:players and TOBY_DIR set to a local worker."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from statistics import median
from threading import Barrier
from time import perf_counter

import chess
from fastapi import HTTPException

from audit_bullet_choices import POSITIONS
from profiles.players import Players


def trial(size):
    with ExitStack() as stack:
        players = Players(stack)
        if players.toby is None:
            raise RuntimeError("Set TOBY_DIR to the local Toby installation")
        pool = stack.enter_context(ThreadPoolExecutor(size))

        def play(fen):
            board = chess.Board(fen)
            gate.wait(timeout=10)
            start = perf_counter()
            try:
                move, info = players.pick("hiraku", board, practice=True, clock=40, base=60, control="bullet")
            except HTTPException as error:
                if error.status_code != 429:
                    raise
                return None
            assert board.is_legal(move)
            return info["toby_used"], info["compact_review"], perf_counter() - start

        results = []
        for offset in range(0, len(POSITIONS), size):
            batch = POSITIONS[offset:offset + size]
            gate = Barrier(len(batch))
            results.extend(pool.map(play, batch))
        completed = [row for row in results if row is not None]
        times = [row[2] for row in completed]
        print(size, "at once,", len(completed), "legal,", len(results)-len(completed), "busy,",
              sum(row[0] for row in completed), "Toby,", sum(row[1] for row in completed), "compact,",
              "median/max ms", round(1000*median(times)), round(1000*max(times)))


if __name__ == "__main__":
    for width in (2, 6):
        trial(width)
