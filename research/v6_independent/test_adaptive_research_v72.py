import random
import unittest
from unittest.mock import patch
import chess
from research.v6_independent.test_long_horizon import Fake
from research.v6_independent.adaptive_research_v72 import (
    ResearchPolicy,DiverseBook,reply_pool,triggers,quiet_gain,correction,MAX_BOARDS)
from bot.book import key

class FakeResearch(ResearchPolicy):
    def __init__(self):
        super().__init__(None)
        self.depths=[]
    def predict(self,boards):
        return Fake.predict(self,boards)

class ResearchTests(unittest.TestCase):
    def test_wide_replies_activate(self):
        b=chess.Board()
        self.assertIn("wide_replies",triggers(b,{"e2e4":.9,"d2d4":.1},["e2e4","d2d4"],[.2,.3],0))
    def test_low_probability_mating_defense(self):
        b=chess.Board()
        for u in ["f2f3","e7e5","g2g4"]:b.push_uci(u)
        p={m.uci():.0001 for m in b.legal_moves}
        p["a7a6"]=.6;p["b7b6"]=.3
        self.assertIn("d8h4",reply_pool(b,p))
    def test_quiet_pressure_detectable(self):
        b=chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
        self.assertGreaterEqual(quiet_gain(b,"a1a7"),2)
    def test_deep_budget_and_legal_distribution(self):
        b=chess.Board()
        a=FakeResearch()
        with patch("research.v6_independent.adaptive_research_v72.triggers",return_value=["forcing"]):
            q=a.weights(b)
        self.assertEqual(a.last_depth,6)
        self.assertLessEqual(a.last_boards,MAX_BOARDS)
        self.assertAlmostEqual(sum(q.values()),1)
        self.assertEqual(set(q),{m.uci() for m in b.legal_moves})
        self.assertEqual(b.fen(),chess.STARTING_FEN)
    def test_deep_evidence_can_override(self):
        q=correction({"a":.55,"b":.45},{"a":.1,"b":.9})
        self.assertGreater(q["b"],q["a"])
    def test_seeded_opening_variety(self):
        b=chess.Board()
        book=DiverseBook.__new__(DiverseBook)
        book.data={"white":{key(b):{"e2e4":100,"d2d4":35,"a2a3":1}},"black":{}}
        picks={book.pick(b,random.Random(i)) for i in range(100)}
        self.assertEqual(picks,{"e2e4","d2d4"})
        self.assertEqual(book.pick(b,random.Random(42)),book.pick(b,random.Random(42)))
        b.fullmove_number=13
        self.assertIsNone(book.pick(b))
if __name__=="__main__":unittest.main()
