import unittest
import chess
from research.v6_independent.tactical_awareness import mate_horizon,metrics

class AwarenessTests(unittest.TestCase):
    def test_exact_mate_and_restore(self):
        b=chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        before=b.fen()
        self.assertEqual(mate_horizon(b),1)
        self.assertEqual(b.fen(),before)
        self.assertFalse(b.move_stack)
    def test_quiet_two(self):
        b=chess.Board("7k/8/5K2/8/5Q2/8/8/8 w - - 0 1")
        self.assertEqual(mate_horizon(b),2)
    def test_no_mate(self):
        self.assertEqual(mate_horizon(chess.Board()),0)
    def test_tied_metrics(self):
        self.assertEqual(metrics([1,1],[1,0])["auroc"],.5)
        self.assertEqual(metrics([1,1],[1,0])["average_precision"],.5)
        self.assertEqual(metrics([2,1],[1,0])["auroc"],1.)
if __name__=="__main__":unittest.main()
