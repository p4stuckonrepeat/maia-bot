import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import chess

from audit_bullet_openings import book_key, collect


class OpeningHistoryTests(unittest.TestCase):
    def test_transpositions_keep_their_own_replies(self):
        board = chess.Board()
        for san in ('Nf3', 'Nf6', 'g3', 'g6'):
            board.push_san(san)
        records = []
        for game_id, sequence in [('18', '1. Nf3 Nf6 2. g3 g6 3. Bg2'),
                                  ('72', '1. g3 g6 2. Nf3 Nf6 3. d4')]:
            records.append(dict(url='test/' + game_id, rules='chess', time_class='bullet',
                                time_control='60', pgn='[White "FabianoCaruana"]\n\n' + sequence + ' *'))
        with TemporaryDirectory() as root:
            folder = Path(root)
            (folder / 'games.json').write_text(json.dumps(records))
            groups = collect(folder, {book_key(board)})
        self.assertEqual(len(groups), 2)
        replies = {order[0].uci(): [m.uci() for m in moves.elements()]
                   for order, (_, moves) in groups.items()}
        self.assertEqual(replies, {'g1f3': ['f1g2'], 'g2g3': ['d2d4']})
