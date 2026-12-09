import unittest
from unittest.mock import patch
import chess
from research.v6_independent.adaptive_horizon import AdaptivePolicy,TalBook,PracticePolicy,extend_allowed
from research.v6_independent.long_horizon import Line
from research.v6_independent.test_long_horizon import Fake

class FakeAdaptive(AdaptivePolicy):
    def __init__(self):
        super().__init__(None)
        self.depths=[]
    def predict(self,boards):
        return Fake.predict(self,boards)

class AdaptiveTests(unittest.TestCase):
    def test_quiet_matches_fixed_two(self):
        b=chess.Board()
        a=FakeAdaptive()
        self.assertEqual(a.weights(b),Fake(2).weights(b))
        self.assertEqual(a.last_depth,2)
        self.assertEqual(max(a.depths),2)
        self.assertEqual(b.fen(),chess.STARTING_FEN)
    def test_extension_gate(self):
        b=chess.Board()
        for u in ("e2e4","d7d5"):b.push_uci(u)
        q={"e4d5":.4,"g1f3":.35,"d2d3":.25}
        lines=[Line("e4d5",1.,b.copy(),.8),Line("g1f3",1.,b.copy(),.9)]
        self.assertTrue(extend_allowed(b,q,lines,[None,None]))
        lines[0].covered_mass=.2
        self.assertFalse(extend_allowed(b,q,lines,[None,None]))
        lines[0].covered_mass=.8
        self.assertFalse(extend_allowed(b,{"e4d5":.9,"g1f3":.06,"d2d3":.04},lines,[None,None]))
    def test_maximum_depth_and_mass(self):
        b=chess.Board()
        a=FakeAdaptive()
        with patch("research.v6_independent.adaptive_horizon.extend_allowed",return_value=True):
            q=a.weights(b)
        self.assertEqual(a.last_depth,6)
        self.assertEqual(max(a.depths),6)
        self.assertLessEqual(len(a.depths),34)
        self.assertAlmostEqual(sum(q.values()),1.)
        self.assertEqual(set(q),{m.uci() for m in b.legal_moves})
        self.assertEqual(b.fen(),chess.STARTING_FEN)
    def test_actual_book(self):
        b=chess.Board();book=TalBook()
        self.assertIn(chess.Move.from_uci(book.pick(b)),b.legal_moves)
        b.push_uci("e2e4")
        self.assertIn(chess.Move.from_uci(book.pick(b)),b.legal_moves)
        b.fullmove_number=13
        self.assertIsNone(book.pick(b))
    def test_book_bypasses_neural_policy(self):
        def fail(b):raise AssertionError("book should bypass inference")
        a=PracticePolicy(fail,TalBook())
        self.assertIsNotNone(a(chess.Board()))
        self.assertEqual(a.last_source,"BOOK_TAL_HISTORICAL")
if __name__=="__main__":unittest.main()
