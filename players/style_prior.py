"""Estimate player preferences against opponents from the same games."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .collect_styles import games
from profiles.toby_style import inputs, START_PLY


def moments(name, paths):
    # Collect sufficient statistics only. Discard archives outside Gaby Part B.
    seen, groups, excluded = set(), [], []
    for game, side in games(name, paths):
        if game.errors or game.headers.get('SetUp') == '1':
            continue
        nodes = list(game.mainline())
        key = sha256(' '.join(n.move.uci() for n in nodes).encode()).hexdigest()[:16]
        if key in seen:
            continue
        seen.add(key)
        if name == 'tal' and game.headers.get('GabyPart') != 'B':
            excluded.append(key)
            continue
        group = int(key, 16) % 10
        if group >= 8 or len(nodes) < START_PLY+2:
            continue
        board = game.board()
        rows = [[], []]
        for i, node in enumerate(nodes):
            if i >= START_PLY:
                # The policy columns are constant and are deliberately discarded.
                x = inputs(board, [node.move], [1.], nodes[i-2].clock())[0, 6:]
                rows[int(board.turn == side)].append(x)
            board.push(node.move)
        # Match the number of moves per side within each game.
        size = min(map(len, rows))
        groups.append((group, np.array([row[:size] for row in rows])))
    result = dict(excluded=excluded)
    for split in (6, 8):
        xy = np.concatenate([r for g, r in groups if g < split], axis=1)
        n = xy.shape[1]
        centered = xy - xy.mean(1,keepdims=True)
        cov = np.einsum('ijk,ijl->kl', centered, centered)/(2*n)
        diff = xy[1].mean(0)-xy[0].mean(0)
        # Ridge-regularized linear discriminant. Scale is tuned on validation games.
        w = np.linalg.solve(cov + .03*np.eye(len(diff)), diff)
        result[str(split)] = [0.]*6+w.tolist()
        print(name, split, sum(g < split for g, _ in groups), 'games', n, 'paired decisions',flush=True)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output')
    parser.add_argument('tal')
    parser.add_argument('hikaru', nargs='+')
    args=parser.parse_args()
    result = dict(tal=moments('tal',[args.tal]),hikaru=moments('hikaru',args.hikaru))
    Path(args.output).write_text(json.dumps(result))
