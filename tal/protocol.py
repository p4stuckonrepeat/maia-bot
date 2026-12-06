"""Deterministic, game-level Tal benchmark protocol; no training dependencies."""
import hashlib
import json

def game_id(game):
    # Entire move sequence + player side; repeated games cannot cross splits.
    return hashlib.sha256(("w" if game["tal"] else "b").encode() + b":" +
                          " ".join(game["moves"]).encode()).hexdigest()

def partition(games):
    unique = {}
    for g in games:
        unique.setdefault(game_id(g), g)
    buckets = [[], [], []]
    for gid, g in sorted(unique.items()):
        bucket = int(gid[:8], 16) % 100
        buckets[0 if bucket < 80 else 1 if bucket < 90 else 2].append(g)
    if min(map(len, buckets)) < 20:
        raise ValueError("Not enough distinct games for stable train/validation/test splits")
    return tuple(buckets)

def fingerprint(*splits):
    return hashlib.sha256(json.dumps([[game_id(g) for g in split] for split in splits],
                                    separators=(",", ":")).encode()).hexdigest()
