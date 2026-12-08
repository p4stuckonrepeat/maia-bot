"""Small deterministic tests; no checkpoint or network needed."""
import io
from types import SimpleNamespace
import unittest

import chess
import chess.pgn
from research.unseen_benchmark import overlap, evaluate, key, fingerprint, ranked

class FakeModel:
    def predict(self,board):
        legal=sorted(m.uci() for m in board.legal_moves)
        return SimpleNamespace(moves={m:1/len(legal) for m in legal},
                               wdl=SimpleNamespace(win=.4,draw=.2,loss=.4))

class BenchmarkTests(unittest.TestCase):
    def test_duplicates_and_truncations(self):
        a=tuple(str(i) for i in range(25))
        self.assertTrue(overlap([a],[a]))
        self.assertTrue(overlap([a],[a[:20]]))
        self.assertTrue(overlap([a[:8]],[a]))
        self.assertFalse(overlap([a],[a[:16]+("different",)]))
        self.assertFalse(overlap([a],[("different",)]))
    def test_fingerprint_order(self):
        self.assertEqual(fingerprint([("a",),("b",)]),fingerprint([("b",),("a",)]))
    def test_outcome_and_legal_prediction(self):
        game=chess.pgn.read_game(io.StringIO('[White "Tal"]\n[Black "Opponent"]\n[Result "0-1"]\n\n1. f3 e5 2. g4 Qh4# 0-1\n'))
        report=evaluate([game],SimpleNamespace(model=FakeModel()),"Tal")
        self.assertEqual(report["overall"]["positions"],2)
        self.assertAlmostEqual(report["overall"]["wdl_brier"],.56)
        self.assertEqual(report["post_opening_three"]["windows"],0)
        self.assertEqual(len(key(game)),4)
    def test_illegal_output_rejected(self):
        policy=SimpleNamespace(model=SimpleNamespace(predict=lambda b:SimpleNamespace(moves={"a1a8":1.})))
        with self.assertRaises(ValueError):
            ranked(policy,chess.Board())
if __name__=="__main__":
    unittest.main()
