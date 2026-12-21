"""Offline full-root Maia selection experiments. Never changes service defaults."""
import argparse
import json
import os
import random
import statistics
import subprocess
import time
from pathlib import Path

import chess

from calibration.human import judge, phase
from calibration.metrics import bands, summarize
from profiles import server
from profiles.difficulty import clock_factor

ROOT = Path(__file__).parent
PHASES = ("opening", "middlegame", "endgame")


def propose(games):
    """Use human upper-tail losses and accuracy to seed a search, not a fitted model."""
    losses = []
    for game in games:
        board = chess.Board()
        for (move, _), loss in zip(game["moves"], game["loss_cp"]):
            if phase(board) == "middlegame":
                losses.append(loss)
            board.push_uci(move)
    k = round(statistics.quantiles(losses, n=100)[94])
    error = sum(x > 30 for x in losses) / len(losses)
    return dict(k=[round(k*.45), k, round(k*1.15)],
                temperature=[round(error*f, 3) for f in (2, 3, 3.5)],
                second=round(error/4, 3))


def pick(dist, scores, params, stage, clock, rng):
    i = PHASES.index(stage)
    pressure = clock_factor(None if clock is None else round(clock*1000))
    k = params["k"][i] * pressure
    temp = params["temperature"][i] * pressure**.25
    best = max(scores.values())
    ranked = sorted((m for m in dist if best-scores[m] <= k),
                    key=scores.get, reverse=True)
    if len(ranked) > 1 and rng.random() < params["second"]:
        return ranked[1]
    return rng.choices(ranked, weights=[dist[m]**(1/temp) for m in ranked])[0]


def play(tier, trace, index, params, judge_engine):
    rng = random.Random(10000*tier + index)
    board = chess.Board()
    moves = []
    latency = []
    clocks = [None, None]
    while not board.is_game_over(claim_draw=True):
        ply = board.ply()
        side = ply % 2
        if ply < len(trace):
            clocks[side] = trace[ply][1]
        clock = clocks[side]
        profile = ("tal", "hiraku")[(ply+index) % 2]
        start = time.monotonic()
        logits = server.policy.logits(profile, board.fen())
        lines = server.search(board, tier, 350 if profile == "tal" else 100, True)
        dist = server.distribution(board, lines, logits, profile, "tuned-v1")
        scores = {pv[0].uci(): cp for pv, cp in lines}
        move = pick(dist, scores, params, phase(board), clock, rng)
        latency.append(round(1000*(time.monotonic()-start)))
        board.push_uci(move)
        moves.append([move, clock])
    game = dict(moves=moves, ms=latency, tier=tier, index=index, params=params)
    game["loss_cp"] = judge(judge_engine, game)
    return game


def run(folder, count):
    groups = json.loads((ROOT / "human-games.json").read_text())
    refs = json.loads((ROOT / "human-stats.json").read_text())
    folder.mkdir(exist_ok=True)
    sf = subprocess.Popen([os.environ["STOCKFISH"]], stdin=-1, stdout=-1, text=True)
    try:
        if not sf.stdout.readline().startswith("Stockfish 15.1 "):
            raise ValueError("Expected Stockfish 15.1")
        for p in server.TARGETS:
            server.policy.logits(p, chess.STARTING_FEN)
        server.search(chess.Board(), 1800, 100, True)
        settings = {t: propose(g) for t, g in groups.items() if len(g) >= 100}
        config = folder / "settings.json"
        if config.exists():
            settings = json.loads(config.read_text())
        else:
            config.write_text(json.dumps(settings, indent=2))
        reports = {}
        for i in range(count):
            for t, params in settings.items():
                dest = folder / f"{t}-{i:03}.json"
                if dest.exists():
                    game = json.loads(dest.read_text())
                    if game["params"] != params:
                        raise ValueError("Use a new folder for changed settings")
                else:
                    game = play(int(t), groups[t][i//2]["moves"], i, params, sf)
                    tmp = dest.with_suffix(".tmp")
                    tmp.write_text(json.dumps(game))
                    tmp.replace(dest)
                completed = reports.setdefault(t, [])
                completed.append(game)
                stats = summarize(completed)
                times = sorted(ms for g in completed for ms in g["ms"])
                report = dict(stats=stats, bands=bands(refs[t], stats),
                              p95_ms=times[int(.95*len(times))], max_ms=max(times))
                (folder / f"{t}.json").write_text(json.dumps(report, indent=2))
                print(t, i+1, stats["acpl"], report["p95_ms"], flush=True)
    finally:
        sf.stdin.close()
        sf.wait()
        if server.engine:
            server.engine.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--count", type=int, default=200, choices=range(1, 201), metavar="N")
    args = parser.parse_args()
    run(args.folder, args.count)
