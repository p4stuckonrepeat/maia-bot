"""Reproduce the 1+0 model inputs on the v41 training partitions only."""
from collections import defaultdict
from hashlib import sha256
from statistics import median
import sys

from .collect_styles import games


def medians(months):
    samples = defaultdict(list)
    for game, side in games('hikaru', months):
        if game.errors or game.headers.get('SetUp') == '1':
            continue
        nodes = list(game.mainline())
        line = ' '.join(n.move.uci() for n in nodes)
        if int(sha256(line.encode()).hexdigest()[:16], 16) % 10 >= 8:
            continue
        for ply in range(2 + int(not side), len(nodes), 2):
            # The annotation on the chosen move would leak time spent deciding.
            clocks = nodes[ply-2].clock(), nodes[ply-1].clock()
            if None not in clocks:
                samples[ply//10].append(clocks)
    yield 0, (60., 60.)
    for index in sorted(samples):
        pairs = samples[index]
        if len(pairs) < 100:
            break
        yield index*10 + 5, tuple(round(median(times), 2) for times in zip(*pairs))


if __name__ == '__main__':
    for ply, clocks in medians(sys.argv[1:]):
        print(ply, clocks)
