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


class SharedTobyTests(unittest.TestCase):
    def test_overlap_preserves_board_and_move_order_and_bounds_work(self):
        from threading import Event
        from .toby import SharedToby
        started, release = Event(), Event()
        worker = Mock()
        received = []

        def predict(board, moves, base, clock, opponent, timeout):
            started.set()
            release.wait(2)
            received.append(board.fen())
            return [1.] + [0.] * (len(moves) - 1)

        worker.predict.side_effect = predict
        service = SharedToby(worker)
        self.addCleanup(service.close)
        self.addCleanup(release.set)
        board = chess.Board()
        first = service.submit(board, 60, 30, 20, 2)
        first_moves = list(board.legal_moves)
        self.assertTrue(started.wait(1))
        board.push_san("e4")
        second = service.submit(board, 60, 29, 19, 2)
        self.assertIsNone(service.submit(board, 60, 28, 18, 2))
        self.assertEqual(worker.predict.call_count, 1)
        release.set()
        self.assertEqual(second.result(list(board.legal_moves))[0], 1.)
        self.assertEqual(first.result(first_moves[::-1])[-1], 1.)
        self.assertTrue(first.used and second.used)
        self.assertEqual(received, [chess.STARTING_FEN, board.fen()])

    def test_late_result_does_not_replace_a_new_request(self):
        from threading import Event
        from .toby import SharedToby
        worker = Mock()
        release = Event()
        def predict(board, moves, base, clock, opponent, timeout):
            release.wait(2)
            return [float(i == clock) for i in range(len(moves))]
        worker.predict.side_effect = predict
        service = SharedToby(worker)
        self.addCleanup(service.close)
        self.addCleanup(release.set)
        board = chess.Board()
        moves = list(board.legal_moves)
        late = service.submit(board, 60, 1, 20, .02)
        self.assertIsNone(late.result(moves))
        current = service.submit(board, 60, 2, 20, 2)
        release.set()
        self.assertEqual(current.result(moves)[2], 1.)
        self.assertFalse(late.used)
