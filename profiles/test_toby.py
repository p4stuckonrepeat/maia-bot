import json
import unittest
from unittest.mock import Mock, patch

import chess

from .toby import Toby


class TobyTests(unittest.TestCase):
    def setUp(self):
        self.bot = Toby.__new__(Toby)
        self.bot.pending = None
        self.bot.completed = 0
        self.bot.process = Mock()
        self.bot.process.poll.return_value = None
        self.board = chess.Board()
        self.board.push_san("e4")
        self.moves = list(self.board.legal_moves)

    def predict(self):
        return self.bot.predict(self.board, self.moves, 60, 33, 25)

    def test_local_work_counts_against_the_deadline(self):
        self.bot.read = Mock(return_value=None)
        with patch("profiles.toby.time.monotonic", side_effect=[10., 10.25]):
            request = self.bot.submit(self.board, 60, 33, 25, timeout=.4)
            self.assertIsNone(request.result(self.moves))
        self.assertAlmostEqual(self.bot.read.call_args.args[0], .15)
        self.assertFalse(request.used)

    def test_forced_return_does_not_consume_next_position(self):
        # A forced line may finish without ever asking for Toby's answer.
        prior = self.bot.submit(self.board, 60, 33, 25, timeout=.4)
        values = {m.uci(): float(i == 1) for i, m in enumerate(self.moves)}
        self.bot.read = Mock(side_effect=[b"{}", json.dumps(values)])
        current = self.bot.submit(self.board, 60, 32, 24, timeout=.4)
        self.assertIsNone(prior.result(self.moves))
        self.assertEqual(current.result(self.moves)[1], 1)
        self.assertTrue(current.used)
        self.assertFalse(prior.used)
        self.assertIsNone(current.result(self.moves))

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

    def test_unresponsive_worker_and_late_reply(self):
        self.assertTrue(self.bot.available())
        self.bot.pending = Mock(deadline=10.)
        with patch("profiles.toby.time.monotonic", return_value=17.), \
             patch("profiles.toby.select.select", return_value=([], [], [])) as poll:
            self.assertFalse(self.bot.available())
            poll.return_value = ([self.bot.process.stdout], [], [])
            self.assertTrue(self.bot.available())
        self.bot.process.poll.return_value = 1
        self.assertFalse(self.bot.available())
