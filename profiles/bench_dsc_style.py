"""Offline selector checks. No service imports this Stockfish evaluation harness.

Example: python -m profiles.bench_dsc_style --pgn Nakamura.pgn --engine stockfish
PGN input is the PGN Mentor Nakamura player archive. This is a descriptive
comparison on historical games, not a held-out test of the training corpus.
"""
import argparse
from functools import partial
import json
from pathlib import Path
import random
from statistics import mean, stdev, variance
from time import perf_counter

import chess
import chess.engine

from .ab_dsc_middlegame import PROFILES, TARGETS, run_selector, tal_rows, tv, zone
from .audit import FINISHED, games
from .dsc_maia_prior import MaiaPrior
from .dsc_middlegame import move_features
from .dsc_native import base_k, choose
from .dsc_policy import DSCPolicy


def attacks(path):
    seen = set()
    for header, moves, ident in games([path]):
        if ident in seen or header["Result"] not in FINISHED:
            continue
        seen.add(ident)
        board = chess.Board()
        for ply, move in enumerate(moves):
            side = board.turn
            if (ply >= 24 and header["White" if side else "Black"] == "Nakamura,Hi"
                    and (board.occupied & ~(board.pawns | board.kings)).bit_count() >= 5
                    and board.legal_moves.count() > 1):
                old = zone(board, side)
                board.push(move)
                if zone(board, side) > old:
                    board.pop()
                    yield board.copy(stack=7)
                    break
            else:
                board.push(move)


def panel(policy, prior, positions, target, field):
    """Expected feature under each distribution, keeping forced moves in the mean."""
    differences, distances = [], []
    for board in positions:
        scores = policy.predict(board, time_control="bullet", mover_elo=target).log_priors
        a, b = [run_selector(partial(choose, value_policy=policy), board, profile, scores, "raw", "bullet",
                             base_k(target), prior=prior)[0] for profile in PROFILES]
        if a.keys() != b.keys():
            raise ValueError("Profiles changed candidate eligibility")
        features = move_features(board, a)
        sign = 1 if field == "tal_sacrifice_margin" else -1
        differences.append(sign * sum((a[u] - b[u]) * getattr(features[u], field) for u in a))
        distances.append(tv(a, b))
    return dict(feature=field, positions=len(positions), mean_advantage=mean(differences),
                mean_total_variation=mean(distances), differing=sum(d > 1e-10 for d in distances))


def score(engine, board):
    # Consecutive shallow root scores, clipped at +/-10 pawns for forced wins.
    if board.is_game_over():
        return -1000 if board.is_checkmate() else 0
    info = engine.analyse(board, chess.engine.Limit(nodes=5000))
    return max(-1000, min(1000, info["score"].relative.score(mate_score=1000)))


def play(engine, policy, prior, target, number):
    rng = random.Random(number)
    board = chess.Board()
    engine.configure({"Clear Hash": None})
    previous = score(engine, board)
    losses = {p: [] for p in PROFILES}
    timings = []
    while not board.is_game_over(claim_draw=True):
        profile = "tal" if board.turn == bool(number % 2) else "hiraku"
        start = perf_counter()
        scores = policy.predict(board, time_control="bullet", mover_elo=target).log_priors
        move, _, _ = choose(board, profile, scores, rng=rng, mode="raw",
                            effective_k=base_k(target), personality_prior=prior, value_policy=policy)
        timings.append(1000 * (perf_counter() - start))
        board.push(move)
        current = score(engine, board)
        losses[profile].append(max(0, previous + current))
        previous = current
    return {p: mean(values) for p, values in losses.items()}, timings


def main():
    from itertools import islice
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pgn", type=Path)
    parser.add_argument("--engine", help="Local Stockfish executable for 50 games per target")
    parser.add_argument("--maia", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    policy = DSCPolicy()
    prior = MaiaPrior() if args.maia else None
    panels = {"tal_sacrifice_margin": [row.board for row in tal_rows(Path("tal/fidelity-100.json"))]}
    if args.pgn:
        panels["hikaru_king_zone"] = list(islice(attacks(args.pgn), 100))
    for field, positions in panels.items():
        if len(positions) != 100:
            raise ValueError("Expected 100 games for " + field)
        for target in TARGETS:
            print(json.dumps(dict(target=target, **panel(policy, prior, positions, target, field))), flush=True)
    if args.engine:
        with chess.engine.SimpleEngine.popen_uci(args.engine) as engine:
            for target in TARGETS:
                games_played = [play(engine, policy, prior, target, i) for i in range(50)]
                times = sorted(ms for _, samples in games_played for ms in samples)
                for profile in PROFILES:
                    acpl = [loss[profile] for loss, _ in games_played]
                    print(json.dumps(dict(profile=profile, target=target, games=len(acpl),
                                          mean_acpl=mean(acpl), sd_acpl=stdev(acpl),
                                          variance_acpl=variance(acpl),
                                          p95_ms=times[int(.95 * len(times))])), flush=True)


if __name__ == "__main__":
    main()
