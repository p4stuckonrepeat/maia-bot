import unittest
from types import SimpleNamespace
import chess
import torch
from research.v6_compensation_evidence import balance,state_delta,evidence,features

class CompensationEvidenceTests(unittest.TestCase):
    def test_material_balance_color(self):
        b=chess.Board("7k/8/8/8/8/8/Q7/K7 w - - 0 1")
        self.assertEqual(balance(b,chess.WHITE),9)
        self.assertEqual(balance(b,chess.BLACK),-9)

    def test_exposure_not_a_value_judgment(self):
        b=chess.Board("7k/8/8/8/8/8/Q7/K7 w - - 0 1")
        q=chess.Board("7k/8/8/8/8/8/8/K7 w - - 0 1")
        self.assertEqual(state_delta(b,q,chess.WHITE)[0],9)

    def test_terminal_mate(self):
        b=chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        v=evidence(SimpleNamespace(),b,{"move":chess.Move.from_uci("g6g7")})
        self.assertEqual(v[:4],[1.,1.,1.,1.])
        self.assertFalse(b.move_stack)

    def test_feature_shapes(self):
        x=torch.zeros(3,11)
        self.assertEqual(features(x,"reply").shape,(3,4))
        self.assertEqual(features(x,"compensation").shape,(3,9))

if __name__=="__main__":
    unittest.main()
