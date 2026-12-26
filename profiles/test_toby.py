import json
import unittest
from unittest.mock import Mock

import chess

from .toby import Toby


class TobyTests(unittest.TestCase):
    def setUp(self):
        self.bot = Toby.__new__(Toby)
        self.bot.pending = False
        self.bot.completed = 0
        self.bot.process = Mock()
        self.bot.process.poll.return_value = None
        self.board = chess.Board()
        self.board.push_san("e4")
        self.moves = list(self.board.legal_moves)

    def predict(self):
        return self.bot.predict(self.board, self.moves, 60, 33, 25)

    def test_timeout_drains_previous_answer_before_reuse(self):
        old = json.dumps({m.uci(): float(i == 0) for i, m in enumerate(self.moves)})
        new = json.dumps({m.uci(): float(i == 1) for i, m in enumerate(self.moves)})
        self.bot.read = Mock(side_effect=[None, None, old, new])
        self.assertIsNone(self.predict())
        self.assertIsNone(self.predict())
        self.assertEqual(self.predict()[1], 1)
        self.assertEqual(self.bot.process.stdin.write.call_count, 2)
        request = json.loads(self.bot.process.stdin.write.call_args.args[0])
        self.assertEqual(request["moves"], ["e2e4"])
        self.assertEqual(request["opponent"], 25)
        self.assertEqual(self.bot.completed, 1)

    def test_rejects_bad_distribution_or_dead_worker(self):
        bad = {m.uci(): 0. for m in self.moves}
        self.bot.read = Mock(side_effect=[b"bad", b"{}", json.dumps(bad),
                                         json.dumps(dict(bad, e7e5=float("nan")))])
        for _ in range(4):
            self.assertIsNone(self.predict())
        self.bot.process.poll.return_value = 1
        self.assertIsNone(self.predict())
        self.assertEqual(self.bot.completed, 0)
