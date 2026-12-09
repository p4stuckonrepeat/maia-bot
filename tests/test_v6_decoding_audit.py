import unittest
from types import SimpleNamespace
import chess
from research.v6_decoding_audit import distribution,primary,repeat_disagreement

class TestDecodingAudit(unittest.TestCase):
    def test_exact_collision_probability(self):
        self.assertAlmostEqual(repeat_disagreement({"a":.5,"b":.5}),.5)
        self.assertAlmostEqual(repeat_disagreement({"a":1.}),0.)
        self.assertEqual(primary({"e2e4":.5,"d2d4":.5}),"d2d4")

    def test_source_weight_formula(self):
        b=chess.Board()
        a,c=map(chess.Move.from_uci,("e2e4","d2d4"))
        api=SimpleNamespace(AGGRESSION=1.4,STYLE_STRENGTH=1.2,
            classical_score=lambda board,m:0.,tal_plan_score=lambda board,m:0.)
        base,styled=distribution(b,[{"move":a,"policy":.8},{"move":c,"policy":.2}],api)
        self.assertAlmostEqual(base[a.uci()],.8)
        self.assertEqual(base,styled)
        self.assertAlmostEqual(repeat_disagreement(styled),.32)

if __name__=="__main__":
    unittest.main()
