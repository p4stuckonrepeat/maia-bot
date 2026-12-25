import os
import unittest
from unittest.mock import patch

import chess.engine
import numpy as np

from bullet_search import BulletSearch, blend, budget


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.board.push_san("e4")
        self.moves = [self.board.parse_san(m) for m in ("e5", "c5", "a6")]
        self.prior = np.array([0., .05, .95])

    def evaluate(self, scores):
        lines = [dict(pv=[move], score=chess.engine.PovScore(score, chess.WHITE))
                 for move, score in zip(self.moves, scores)]
        return blend(self.board, self.moves, self.prior, lines)

    def test_black_only_defense_outside_shortlist(self):
        result = self.evaluate(map(chess.engine.Cp, [10, 70, 200]))
        np.testing.assert_array_equal(result, [1., 0., 0.])

    def test_variety_within_safe_band(self):
        result = self.evaluate(map(chess.engine.Cp, [20, 20, 60]))
        self.assertGreater(result[0], 0)
        self.assertGreater(result[1], result[0])
        self.assertEqual(result[2], 0)
        self.assertAlmostEqual(result.sum(), 1.)

    def test_mate_distance(self):
        result = self.evaluate(map(chess.engine.Mate, [-1, -3, 1]))
        np.testing.assert_array_equal(result, [1., 0., 0.])

    def test_time_pressure(self):
        self.assertLess(budget(2, self.prior, False)[0], budget(9, self.prior, False)[0])
        self.assertLess(budget(60, self.prior, True)[0], budget(60, self.prior, False)[0])

    def test_failure_falls_back_and_releases_process(self):
        search = BulletSearch("stockfish")
        with patch.object(chess.engine.SimpleEngine, "popen_uci") as launch:
            launch.return_value.analyse.side_effect = TimeoutError
            with self.assertLogs(level="ERROR"):
                self.assertIsNone(search.review(self.board, self.moves, self.prior, 60, True))
            launch.return_value.close.assert_called_once()
            self.assertIsNone(search.engine)

    @unittest.skipUnless(os.getenv("CARUANA_STOCKFISH"), "requires Stockfish")
    def test_real_bullet_and_rapid_routing(self):
        from bot import Bot, History
        bot = Bot("caruana", threads=1, seed=3, bullet_engine=os.environ["CARUANA_STOCKFISH"])
        self.addCleanup(bot.close)
        h = History()
        for uci in ("f2f3", "e7e5", "g2g4"):
            h.push(chess.Move.from_uci(uci))
        fen = h.board.fen()
        move, info = bot.choose(h, practice=True, base=60, clock=2)
        self.assertEqual(move.uci(), "d8h4")
        self.assertTrue(info["uses_stockfish"])
        self.assertEqual(info["think"], 0)
        self.assertEqual(h.board.fen(), fen)
        with patch.object(bot.search, "review", side_effect=AssertionError):
            bot.choose(History(), practice=True, base=600, clock=600)
