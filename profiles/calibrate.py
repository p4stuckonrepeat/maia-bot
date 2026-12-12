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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pairs")
    parser.add_argument("anchor", type=float)
    parser.add_argument("target", type=float)
    args = parser.parse_args()
    with open(args.pairs) as f:
        print(estimate([(float(r["white"]), float(r["black"])) for r in csv.DictReader(f)],
                       args.anchor, args.target))
