"""Paired-opening bootstrap for score vs one fixed rating anchor."""
import argparse
import csv
import math
import random
import statistics


def estimate(pairs, anchor, target):
    if len(pairs) < 100:
        raise ValueError("Collect at least 100 color-reversed pairs")
    if any(v not in (0., .5, 1.) for pair in pairs for v in pair):
        raise ValueError("Use 1, 0.5 or 0 from the profile's perspective")
    results = [(a + b)/2 for a, b in pairs]
    if len(set(results)) == 1:
        raise ValueError("No between-pair variation, use more varied opposition/openings")

    def elo(p):
        if p in (0, 1):
            return math.inf if p else -math.inf
        return anchor + 400 * math.log10(p / (1 - p))

    rng = random.Random(714)
    replicas = sorted(elo(sum(rng.choices(results, k=len(results))) / len(results))
                      for _ in range(10000))
    lo, hi = replicas[249], replicas[9749]
    return {"games": 2*len(results), "estimate": elo(statistics.mean(results)),
            "lower95": lo, "upper95": hi, "within_50": target-50 <= lo <= hi <= target+50}


PIPELINES = ("multipv_reweight", "maia_sample_vet")
TARGETS = (2720, 3200)


def compare(rows):
    """Use matched pairs against one independently measured anchor per target."""
    rows = list(rows)
    table = []
    for target in TARGETS:
        subset = [r for r in rows if int(r["target"]) == target]
        groups = {v: {} for v in PIPELINES}
        for r in subset:
            group = groups[r["pipeline"]]
            key = r["opening_id"]
            pair = (float(r["white"]), float(r["black"]))
            if not key or key in group or any(x not in (0., .5, 1.) for x in pair):
                raise ValueError("Invalid pair or repeated opening")
            group[key] = pair
        if set(groups[PIPELINES[0]]) != set(groups[PIPELINES[1]]):
            raise ValueError("Pipeline openings must match")
        for field in ("anchor_id", "anchor_elo", "clock", "pool"):
            if subset and (not subset[0][field] or len({r[field] for r in subset}) != 1):
                raise ValueError("Missing or mixed " + field)
        for pipeline, group in groups.items():
            pairs = [group[k] for k in sorted(group)]
            row = dict(target=target, pipeline=pipeline, games=2*len(pairs),
                       points=sum(sum(pair) for pair in pairs), estimate=None, within_50=False)
            if subset:
                anchor = float(subset[0]["anchor_elo"])
                if not math.isfinite(anchor):
                    raise ValueError("Nonfinite anchor")
                try:
                    row.update(estimate(pairs, anchor, target))
                    row["error"] = abs(row["estimate"] - target)
                except ValueError as exc:
                    row["reason"] = str(exc)
            table.append(row)
    return table


def pilot_report(directory):
    import chess.pgn
    from pathlib import Path
    for target, profile in zip(TARGETS, ("tal", "hiraku")):
        for pipe in PIPELINES:
            name = f"{profile}-{target}-{pipe}"
            wins = draws = losses = turns = slow = fallback = 0
            with (Path(directory) / f"{profile}-{pipe}.pgn").open() as f:
                while (game := chess.pgn.read_game(f)) is not None:
                    b = game.end().board()
                    result = game.headers["Result"]
                    if game.errors or result == "*" or b.result(claim_draw=True) != result:
                        raise ValueError("Unverified game")
                    if name not in (game.headers["White"], game.headers["Black"]):
                        raise ValueError("Wrong pairing")
                    if result == "1/2-1/2":
                        draws += 1
                    elif (game.headers["White"] == name) == (result == "1-0"):
                        wins += 1
                    else:
                        losses += 1
                    turns += int(game.headers["Turns"])
                    slow += int(game.headers["Slow"])
                    fallback += int(game.headers["Fallback"])
            print(name, dict(wins=wins, draws=draws, losses=losses, turns=turns,
                             slow=slow, fallback=fallback, measured_elo=None))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pairs")
    parser.add_argument("anchor", type=float, nargs="?")
    parser.add_argument("target", type=float, nargs="?")
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    if args.pilot:
        pilot_report(args.pairs)
    else:
        with open(args.pairs) as f:
            rows = csv.DictReader(f)
            if args.anchor is None and args.target is None:
                for row in compare(rows):
                    print(row)
            elif args.anchor is None or args.target is None:
                parser.error("Provide both anchor and target or neither")
            else:
                print(estimate([(float(r["white"]), float(r["black"])) for r in rows],
                               args.anchor, args.target))
