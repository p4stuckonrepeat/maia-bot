"""Loopback-free HTTP app benchmark: use pinned weights and a synthetic local key."""
import argparse
import concurrent.futures
import json
import math
import os
import random
import resource
import statistics
import time

import chess
from fastapi.testclient import TestClient

from .dsc_native import create_app
from .history import history_for_board


def positions(n, seed):
    rng = random.Random(seed)
    out = []
    used = set()
    while len(out) < n:
        b = chess.Board()
        for ply in range(90):
            if b.is_game_over():
                break
            if ply >= 12 and ply % 3 == 0 and b.fen() not in used:
                base, moves = history_for_board(b)
                out.append((b.fen(), {"root_fen": base, "moves": moves}))
                used.add(b.fen())
                if len(out) == n:
                    break
            b.push(rng.choice(list(b.legal_moves)))
    return out


def stats(samples):
    ordered = sorted(samples)
    return dict(p50=round(statistics.median(ordered), 2),
                p95=round(ordered[math.ceil(.95 * len(ordered)) - 1], 2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positions", type=int, default=60)
    parser.add_argument("--threads", type=int, default=2)
    a = parser.parse_args()
    if not 4 <= a.positions <= 1000 or not 1 <= a.threads <= 4:
        parser.error("Expected 4–1000 positions and 1–4 threads")
    os.environ.update(MOVE_KEY="generated-local-benchmark-only", DSC_NATIVE_THREADS=str(a.threads))
    key = {"X-Move-Key": os.environ["MOVE_KEY"]}

    def body(i, fen, history):
        tal = i % 2 == 0
        return dict(fen=fen, history=history, personality="tal" if tal else "hiraku",
                    target_elo=2720 if tal else 3200,
                    mode="raw", time_control="bullet", seed=i)

    data = positions(a.positions + 10, 1024)
    cold = time.perf_counter()
    with TestClient(create_app()) as client:
        startup_ms = (time.perf_counter() - cold) * 1000
        totals, inference = [], []
        for i, (fen, history) in enumerate(data[:a.positions]):
            now = time.perf_counter()
            reply = client.post("/move", headers=key, json=body(i, fen, history))
            totals.append((time.perf_counter() - now) * 1000)
            reply.raise_for_status()
            r = reply.json()
            assert r["search_calls"] == 0 and not r["uses_stockfish"]
            assert chess.Board(fen).is_legal(chess.Move.from_uci(r["uci"]))
            inference.append(r["timing"]["dsc_ms"])
        # Intentional contention probes, measured separately from latency.
        statuses = {}
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            for i in range(0, 10, 2):
                run = [pool.submit(client.post, "/move", headers=key,
                       json=body(a.positions+j, *data[a.positions+j])) for j in (i, i+1)]
                for job in run:
                    code = job.result().status_code
                    statuses[code] = statuses.get(code, 0) + 1
        print(json.dumps(dict(positions=a.positions, threads=a.threads,
            startup_ms=round(startup_ms, 2), inference_ms=stats(inference),
            testclient_request_ms=stats(totals), peak_rss_mib=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1),
            simultaneous_pairs_status=statuses, measurement="local in-process ASGI; no proxy, network or iPhone"),
            indent=2))


if __name__ == "__main__":
    main()
