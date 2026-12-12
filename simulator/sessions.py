"""Descriptive replay of completed games, offline and dependency-free."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from statistics import mean, median
import sys

POINTS = {"W": 1, "D": .5, "L": 0}


def timestamp(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("Include timezone in timestamps")
    return dt.astimezone(timezone.utc)


def describe(values):
    if not values:
        return None
    return {"n": len(values), "mean": round(mean(values), 4),
            "median": median(values), "min": min(values), "max": max(values)}


def results(outcomes, gap_minutes=None):
    """Consume chronological game records. Preserve observed session boundaries."""
    if gap_minutes is not None and not 0 < gap_minutes < float("inf"):
        raise ValueError("gap_minutes must be positive and finite")
    sessions, gaps, durations, lengths = [], [], [], []
    counts = Counter()
    runs = {k: Counter() for k in POINTS}
    thirds = [[], [], []]
    deltas = []
    position = {}
    current = []
    last_end = first_start = None
    timed = None
    session_id = None
    seen = set()

    def close():
        if not current:
            return
        n = len(current)
        lengths.append(n)
        values = [POINTS[k] for k in current]
        entry = {"games": n, "score_rate": round(mean(values), 4),
                 "wdl": [current.count(k) for k in POINTS]}
        if timed:
            minutes = round((last_end-first_start).total_seconds()/60, 3)
            entry["elapsed_minutes"] = minutes
            durations.append(minutes)
        for i, value in enumerate(values, 1):
            position.setdefault(i, []).append(value)
        if n >= 3:
            width = n//3
            parts = (values[:width], values[width:-width], values[-width:])
            for bucket, part in zip(thirds, parts):
                bucket.append(mean(part))
            deltas.append(mean(parts[2])-mean(parts[0]))
        previous, size = current[0], 0
        for result in current:
            if result != previous:
                runs[previous][size] += 1
                previous, size = result, 0
            size += 1
        runs[previous][size] += 1
        sessions.append(entry)
        current.clear()

    for line, item in enumerate(outcomes, 1):
        if isinstance(item, str):
            item = {"result": item}
        if not isinstance(item, dict) or item.get("result") not in ("W", "D", "L"):
            raise ValueError(f"Game {line} needs W, D or L")
        has_time = "start" in item or "end" in item
        if has_time and not {"start", "end"} <= item.keys():
            raise ValueError("Both start and end required")
        if timed is None:
            timed = has_time
        if timed != has_time or (gap_minutes is not None and not timed):
            raise ValueError("Use timestamps consistently and for gap-based grouping")
        group = item.get("session", "")
        if not isinstance(group, str):
            raise ValueError("Session identifiers must be strings")
        if gap_minutes is not None and "session" in item:
            raise ValueError("Choose either explicit sessions or gap grouping")
        boundary = bool(current) and group != session_id
        if timed:
            start, end = timestamp(item["start"]), timestamp(item["end"])
            if end < start or (last_end and start < last_end):
                raise ValueError(f"Game {line} overlaps or is out of order")
            if last_end:
                gap = (start-last_end).total_seconds()/60
                if gap_minutes is not None:
                    boundary = gap >= gap_minutes
                if boundary:
                    gaps.append(round(gap, 3))
        if boundary:
            close()
            if group in seen:
                raise ValueError("Session identifiers must be contiguous")
        if group:
            seen.add(group)
        session_id = group
        if timed:
            if not current:
                first_start = start
            last_end = end
        current.append(item["result"])
        counts[item["result"]] += 1
    close()
    total = sum(counts.values())
    return {"games": total, "session_count": len(sessions),
            "score_rate": round((counts["W"]+.5*counts["D"])/total, 4) if total else None,
            "wdl": [counts[k] for k in POINTS], "games_per_session": describe(lengths),
            "elapsed_minutes": describe(durations), "break_minutes": describe(gaps),
            "observed_run_counts": {k: dict(sorted(v.items())) for k,v in runs.items()},
            "score_by_third": [describe(part) for part in thirds],
            "last_minus_first_score": describe(deltas),
            "score_by_game_number": {i: {"n":len(v), "score":round(mean(v),4)}
                                     for i,v in position.items()},
            "sessions": sessions}


def records(stream):
    for line in stream:
        if line.strip():
            yield json.loads(line)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("input", nargs="?", type=argparse.FileType("r"), default=sys.stdin)
    cli.add_argument("--gap-minutes", type=float)
    args = cli.parse_args()
    print(json.dumps(results(records(args.input), args.gap_minutes), indent=2, allow_nan=False))
