"""Experimental, uncalibrated centipawn tolerances."""
import random

K_CP = {3200: 20, 2720: 60, 1800: 300, 1600: 400}


def base_k(target):
    points = sorted(K_CP)
    if target <= points[0]:
        return K_CP[points[0]]
    for lo, hi in zip(points, points[1:]):
        if target <= hi:
            return K_CP[lo] + (target - lo) * (K_CP[hi] - K_CP[lo]) / (hi - lo)
    return K_CP[points[-1]]


def vet(weights, scores, target, rng=random, *, k=None):
    """Weighted sample without replacement, then reweight the survivors."""
    if k is None:
        k = base_k(target)
    pool = dict(weights)
    sampled = []
    for _ in range(min(20, len(pool))):
        move = rng.choices(list(pool), weights=list(pool.values()))[0]
        sampled.append(move)
        del pool[move]
    best = max(scores.values())
    survivors = [m for m in sampled if best - scores[m] <= k]
    if not survivors:
        return max(sampled, key=scores.get), 0
    return rng.choices(survivors, weights=[weights[m] for m in survivors])[0], len(survivors)
