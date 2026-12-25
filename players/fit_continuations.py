"""Estimate opening preferences from the same 1+0 training split as Bullet."""
from collections import Counter, defaultdict
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

import chess
import chess.pgn


def fit(source, output):
    counts = defaultdict(Counter)
    seen = set()
    for path in sorted(source.glob('*.json')):
        for record in json.loads(path.read_text()):
            game_id = record['url'].split('/')[-1]
            if game_id in seen or int(sha256(game_id.encode()).hexdigest(), 16) % 10 < 2:
                continue
            if (record['rules'], record['time_class'], record['time_control']) != ('chess', 'bullet', '60'):
                continue
            game = chess.pgn.read_game(io.StringIO(record['pgn']))
            if not game or game.errors or game.board().fen() != chess.STARTING_FEN:
                continue
            seen.add(game_id)
            board = game.board()
            for move in game.mainline_moves():
                if board.ply() >= 16:
                    break
                player = game.headers['White' if board.turn else 'Black']
                if player.lower() == 'fabianocaruana':
                    key = ' '.join(board.fen().split()[:4])
                    counts[key][move.uci()] += 1
                board.push(move)
    common = {key: c for key, c in counts.items() if sum(c.values()) >= 4}
    output.write_text(json.dumps(common, sort_keys=True, indent=1) + '\n')
    print(len(common), 'recurring positions')


if __name__ == '__main__':
    fit(*map(Path, sys.argv[1:]))
