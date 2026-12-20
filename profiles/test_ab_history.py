"""Offline exact-distribution tests; no model downloads."""
import math
import unittest

import chess

from .ab_history import TEMPERATURES, selector_probs, temperatures


class HistoryABTests(unittest.TestCase):
    def setUp(self):
        self.board = chess.Board()
        self.own = {m.uci():-12.0 for m in self.board.legal_moves}
        self.own.update(e2e4=0.,d2d4=-1.,g1f3=-3.)
        self.other = self.own | {"d2d4": -2.0}

    def test_raw_matches_truncated_temperature(self):
        top, probs = selector_probs(self.board,self.own)
        self.assertEqual(top,"e2e4")
        self.assertEqual(set(probs),{"e2e4","d2d4"})
        self.assertAlmostEqual(sum(probs.values()),1.)
        self.assertAlmostEqual(probs["d2d4"]/probs["e2e4"],math.exp(-1/.85))

    def test_signature_matches_relative_contrast(self):
        top, probs = selector_probs(self.board,self.own,other=self.other)
        self.assertEqual(top,"e2e4")
        self.assertAlmostEqual(probs["d2d4"]/probs["e2e4"],math.exp(-1/.85+.30))
        self.assertNotIn("g1f3",probs)

    def test_temperature_split_keeps_entire_games_together(self):
        metrics = {t:(.2,t) for t in TEMPERATURES}
        data = {("tal",arm):{"temperature_variants":metrics} for arm in ("fen","history")}
        rows = [("tal",str(i),"other",data) for i in range(10) for _ in range(3)]
        result = temperatures(rows,"tal",101)
        self.assertEqual((result["dev_games"],result["test_games"]),(6,4))
        self.assertEqual(result["selected_by_dev_history_nll"],.55)
        self.assertEqual(temperatures(list(reversed(rows)),"tal",101),result)


if __name__ == "__main__":
    unittest.main()
