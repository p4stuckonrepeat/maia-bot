"""Experimental, uncalibrated centipawn tolerances."""
import random

K_CP = {3200: 20, 2720: 60, 1800: 300, 1600: 400}


def vet(weights, scores, target, rng=random):
    """Weighted sample without replacement, then reweight the survivors."""
    pool = dict(weights)
    sampled = []
    for _ in range(min(20, len(pool))):
        move = rng.choices(list(pool), weights=list(pool.values()))[0]
        sampled.append(move)
        del pool[move]
    best = max(scores.values())
    survivors = [m for m in sampled if best - scores[m] <= K_CP[target]]
    if not survivors:
        return max(sampled, key=scores.get), 0
    return rng.choices(survivors, weights=[weights[m] for m in survivors])[0], len(survivors)
