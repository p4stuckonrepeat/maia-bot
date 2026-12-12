"""Remote demo versus local Stockfish. Run from any directory with run.sh."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import random
import time
from urllib.parse import urlparse

import chess
import chess.engine
import chess.pgn
import requests

TIERS = [2800, 3000, 3100, 3200]
TARGET = {"tal": 2720, "hiraku": 3200}
CLOCK = {"tal": 600, "hiraku": 60}
PIPES = ("multipv_reweight", "maia_sample_vet")
SUITE = Path(__file__).with_name("openings.tsv")
BINS = ("0-20", "21-50", "51-100", "101-200", "201+")


def schedule():
    rows = [line.split("\t") for line in SUITE.read_text().splitlines()]
    assert len(rows) == 100
    # Cycle families before repeating one. Five pairs per family per tier.
    for j in range(20):
        for i in range(5):
            idx = i * 20 + j
            family, moves = rows[idx]
            yield idx, family, moves, TIERS[(i+j) % 4]


def fit(score, anchors):
    if not 0 < score < 1:
        return None
    lo, hi = 0., 6000.
    for _ in range(44):
        mid = (lo + hi) / 2
        expected = sum(n / (1 + 10 ** ((a-mid)/400)) for a, n in anchors.items())
        if expected < score * sum(anchors.values()):
            lo = mid
        else:
            hi = mid
    return round((lo+hi)/2, 1)


def strength(pairs):
    groups = collections.defaultdict(list)
    for pair in pairs:
        groups[pair["actual"]].append(sum(g["score"] for g in pair["games"])/2)
    anchors = {a: len(v) for a, v in groups.items()}
    avg = sum(sum(v) for v in groups.values())/len(pairs)
    out = {"uci_scale_estimate": fit(avg, anchors), "ci95": None, "platform_elo": None}
    if len(pairs) != 100 or not any(len(set(g)) > 1 for g in groups.values()):
        return out
    rng = random.Random(2026)
    samples = sorted(sum(sum(rng.choices(v, k=len(v))) for v in groups.values())/len(pairs)
                     for _ in range(5000))
    out["ci95"] = [fit(samples[i], anchors) for i in (124, 4874)]
    return out


class Demo:
    def __init__(self, url):
        self.base = url.rstrip("/")
        parsed = urlparse(url)
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Keep credentials out of DEMO_URL")
        if parsed.scheme != "https" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Use HTTPS for remote demo")
        self.http = requests.Session()
        if os.getenv("MOVE_KEY"):
            self.http.headers["X-Move-Key"] = os.environ["MOVE_KEY"]
        r = self.http.get(self.base+"/health", timeout=30, allow_redirects=False)
        if r.status_code != 200 or r.json().get("posture") != "demo":
            raise ValueError("Requires a healthy POSTURE=demo server")

    def move(self, b, profile, pipeline):
        body = dict(fen=b.fen(), personality=profile, target_elo=TARGET[profile],
                    style_version="tuned-v1", pipeline_version=pipeline)
        r = self.http.post(self.base+"/move", json=body, timeout=60, allow_redirects=False)
        r.raise_for_status()
        result = r.json()
        if r.headers.get("X-Pipeline") != pipeline or result["style_version"] != "tuned-v1":
            raise RuntimeError("Unexpected pipeline or style")
        return b.parse_uci(result["uci"])


def opening(line):
    b = chess.Board()
    for uci in line.split():
        b.push_uci(uci)
    return b


def play(demo, opponent, line, side, profile, pipeline, seconds):
    b = opening(line)
    clocks = {True: float(seconds), False: float(seconds)}
    game_id = object()
    moves, timings = [], []
    while True:
        result = b.outcome(claim_draw=True)
        if result:
            winner, end = result.winner, result.termination.name
            break
        turn = b.turn
        start = time.monotonic()
        if turn == side:
            m = demo.move(b, profile, pipeline)
        else:
            limit = chess.engine.Limit(white_clock=clocks[True], black_clock=clocks[False],
                                       white_inc=0, black_inc=0)
            m = opponent.play(b, limit, game=game_id).move
        elapsed = time.monotonic() - start
        clocks[turn] -= elapsed
        if turn == side:
            timings.append(round(1000*elapsed))
        if clocks[turn] <= 0:
            winner = None if b.has_insufficient_material(not turn) else not turn
            end = "flag" if side == turn else "opponent_flag"
            break
        if m not in b.legal_moves:
            raise RuntimeError("Illegal move")
        b.push(m)
        moves.append(m.uci())
    return dict(white=side, score=.5 if winner is None else int(winner == side),
                end=end, moves=moves, latency=timings)


def judge_move(judge, board, move, depth):
    def score(info):
        return info["score"].pov(board.turn).score(mate_score=100000)
    limit = chess.engine.Limit(depth=depth)
    best = judge.analyse(board, limit)
    if best["pv"][0] == move:
        return 0
    chosen = judge.analyse(board, limit, root_moves=[move])
    return max(0, score(best)-score(chosen))


def review(judge, line, g, depth):
    b = opening(line)
    losses = []
    for uci in g["moves"]:
        move = b.parse_uci(uci)
        if b.turn == g["white"]:
            losses.append(judge_move(judge, b, move, depth))
        b.push(move)
    g["loss"] = losses


def histogram(losses):
    if not losses:
        return None
    counts = collections.Counter(sum(x > bound for bound in (20, 50, 100, 200)) for x in losses)
    return {key: round(counts[i]/len(losses), 5) for i, key in enumerate(BINS)}


def summary(games):
    n = len(games)
    points = sum(g["score"] for g in games)
    return dict(games=n, score_rate=round(points/n, 5),
                **{name: round(sum(g["score"] == k for g in games)/n, 5)
                   for k, name in [(1,"win"), (.5,"draw"), (0,"loss")]},
                flag_rate=round(sum(g["end"] == "flag" for g in games)/n, 5),
                time_forfeit_rate=round(sum(g["end"] == "flag" and g["score"] == 0
                                            for g in games)/n, 5),
                opponent_flag_rate=round(sum(g["end"] == "opponent_flag" for g in games)/n, 5))


def report(pairs, human):
    games = [g for pair in pairs for g in pair["games"]]
    losses = [x for g in games for x in g["loss"]]
    lat = sorted(x for g in games for x in g["latency"])
    dist = histogram(losses)
    ref = human.get("target_distribution")
    scores = {}
    for key in ("tier", "family"):
        scores[key] = {str(v): summary([g for p in pairs if p[key] == v for g in p["games"]])
                       for v in sorted(set(p[key] for p in pairs))}
    errors = sum(x > 100 for x in losses)
    return {**summary(games), **strength(pairs), "by": scores,
            "judged_moves": len(losses), "loss_cp_fractions": dist,
            "tactical_proxy_errors_per_game": round(errors/len(games), 4),
            "games_with_error_rate": sum(any(x > 100 for x in g["loss"]) for g in games)/len(games),
            "p95_request_ms": lat[math.ceil(.95*len(lat))-1] if lat else None,
            "human": human or None,
            "human_total_variation": round(sum(abs(dist[k]-ref[k]) for k in BINS)/2, 5)
            if ref and dist else None}


def references(path, spec, profile, historical, limit):
    # Reservoir sample so long files are not reduced to the earliest games.
    rng = random.Random(507)
    seen, sample = 0, []
    with path.open(encoding="utf-8-sig") as f:
        while (game := chess.pgn.read_game(f)) is not None:
            if game.errors or game.board().fen() != chess.STARTING_FEN:
                raise ValueError("Expected valid standard PGN from the initial position")
            h = game.headers
            b = game.board()
            for move in game.mainline_moves():
                who = "White" if b.turn else "Black"
                if historical:
                    match = h[who].casefold() == spec["player"].casefold()
                else:
                    rating = h.get(who+"Elo", "")
                    match = (rating.isdigit() and abs(int(rating)-TARGET[profile]) <= 50
                             and h.get("TimeControl") == str(CLOCK[profile])+"+0")
                if b.ply() >= 10 and match and not b.is_game_over():
                    seen += 1
                    item = (b.fen(), move.uci())
                    if len(sample) < limit:
                        sample.append(item)
                    else:
                        index = rng.randrange(seen)
                        if index < limit:
                            sample[index] = item
                b.push(move)
    if not sample:
        raise ValueError(f"No matching human positions in {path}")
    return sample


def engine(path):
    sf = chess.engine.SimpleEngine.popen_uci(path)
    sf.configure({"Threads": 1, "Hash": 32, "Skill Level": 20, "UCI_LimitStrength": False})
    return sf


def save(path, data):
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False)+"\n")
    tmp.replace(path)


def run(args):
    demo = Demo(args.url)
    folder = args.output.resolve().parent
    folder.mkdir(exist_ok=True, parents=True)
    state_path = args.output.with_suffix(".state")
    config = json.loads(args.reference.read_text()) if args.reference else {}
    opponent = engine(args.stockfish)
    try:
        cap = opponent.options["UCI_Elo"].max
        tiers = {str(t): min(t, cap) for t in TIERS}
        meta = dict(engine=opponent.id["name"], requested_to_actual=tiers, judge_depth=args.depth,
                    paired_games_per_arm=2*args.pairs, demo=args.url,
                    clocks_seconds=CLOCK, increment=0, style="tuned-v1", label=args.label,
                    suite_sha256=hashlib.sha256(SUITE.read_bytes()).hexdigest(),
                    error_definition=">100 cp loss (tactical proxy, includes positional errors)",
                    strength_scale="Nominal UCI opposition only. No platform Elo or anchor uncertainty.",
                    ci_method="5000 tier-stratified opening-pair bootstrap draws at 100 pairs",
                    reference_config=config, sample=args.sample)
        if args.reference:
            meta["reference_hashes"] = {name: hashlib.sha256((args.reference.parent/name).read_bytes()).hexdigest()
                                        for spec in config.values() for k,name in spec.items()
                                        if k in ("historical","target")}
        state = json.loads(state_path.read_text()) if state_path.exists() else dict(meta=meta, arms={}, human={})
        if state["meta"] != meta:
            raise ValueError("Changed run configuration. Use a new --output.")
        def checkpoint():
            save(state_path, state)
            arms = {k: report(v, state["human"].get(k, {})) for k,v in state["arms"].items() if v}
            save(args.output, dict(complete=len(arms)==4 and all(v["games"]==2*args.pairs for v in arms.values()),
                                   arms=arms, settings=meta))
        if state["arms"]:
            checkpoint()
        with engine(args.stockfish) as judge:
            for profile in TARGET:
                spec = config.get(profile, {})
                for pipe in PIPES:
                    key = profile+"-"+pipe
                    if spec and key not in state["human"]:
                        h = {}
                        if "historical" in spec:
                            items = references(args.reference.parent/spec["historical"], spec, profile, True, args.sample)
                            matches = sum(demo.move(chess.Board(fen), profile, pipe).uci()==uci for fen,uci in items)
                            h.update(historical_n=len(items), agreement=matches/len(items))
                        if "target" in spec:
                            items = references(args.reference.parent/spec["target"], spec, profile, False, args.sample)
                            quality = [judge_move(judge, chess.Board(fen), chess.Move.from_uci(uci), args.depth)
                                       for fen,uci in items]
                            h.update(target_n=len(items), target_distribution=histogram(quality))
                        state["human"][key] = h
                        checkpoint()
                for n,(idx,family,line,tier) in enumerate(schedule()):
                    if n >= args.pairs:
                        break
                    for pipe in PIPES[::(-1 if n%2 else 1)]:
                        key = profile+"-"+pipe
                        pairs = state["arms"].setdefault(key, [])
                        if len(pairs) > n:
                            continue
                        actual = tiers[str(tier)]
                        opponent.configure({"UCI_LimitStrength": True, "UCI_Elo": actual})
                        games = [play(demo, opponent, line, color, profile, pipe, CLOCK[profile])
                                 for color in (True, False)]
                        for game in games:
                            review(judge, line, game, args.depth)
                        pairs.append(dict(id=idx, family=family, tier=tier, actual=actual, games=games))
                        checkpoint()
                        print(key, len(pairs), "/", args.pairs, flush=True)
    finally:
        opponent.quit()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--url", default=os.environ.get("DEMO_URL","http://127.0.0.1:8080"))
    cli.add_argument("--stockfish", default=os.environ.get("STOCKFISH","/usr/games/stockfish"))
    cli.add_argument("--output", type=Path, default=Path("report.json"))
    cli.add_argument("--reference", type=Path)
    cli.add_argument("--sample", type=int, default=500)
    cli.add_argument("--pairs", type=int, default=100)
    cli.add_argument("--depth", type=int, default=14)
    cli.add_argument("--label", default="demo-b5185eb")
    args = cli.parse_args()
    if not (1 <= args.pairs <= 100 and args.depth > 0 and args.sample > 0):
        cli.error("Use 1..100 pairs and positive depth and sample")
    run(args)
