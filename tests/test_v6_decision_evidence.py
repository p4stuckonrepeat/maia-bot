import unittest
from types import SimpleNamespace
import chess
import torch
from research.v6_decision_evidence import expected,response_summary,fit,score

class DecisionEvidenceTests(unittest.TestCase):
    def test_native_value_perspective(self):
        self.assertAlmostEqual(expected((650,200,150)),.75)
        with self.assertRaises(ValueError):
            expected((650,200,50))

    def test_terminal_mate_is_exact(self):
        b=chess.Board("7k/8/5KQ1/8/8/8/8/8 w - - 0 1")
        api=SimpleNamespace()
        self.assertEqual(response_summary(api,b,{"move":chess.Move.from_uci("g6g7")},b.turn),(1.,1.,1.,False))
        self.assertFalse(b.move_stack)

    def test_opponent_reply_inverts_value(self):
        b=chess.Board()
        api=SimpleNamespace(DEFAULT_CFG={"elo":2800,"oppo_elo":2600},
            choose_raw=lambda board,cfg,candidates:(None,[{"move":chess.Move.from_uci("e7e5"),"policy":.6,"wdl":(600,200,200)}]))
        low,avg,mass,mate=response_summary(api,b,{"move":chess.Move.from_uci("e2e4")},b.turn)
        self.assertAlmostEqual(low,.3)
        self.assertAlmostEqual(avg,.3)
        self.assertAlmostEqual(mass,.6)
        self.assertFalse(mate)

    def test_control_and_fit(self):
        r=dict(game="a",moves=["a2a3","a2a4"],target="a2a4",result=1.,
            x=torch.tensor([[-.2,0.,.2,.1,.2,.6,0.],[-1.7,0.,.8,.7,.8,.6,0.]],dtype=torch.float64))
        w=fit([r]*20,"value")
        self.assertTrue(torch.isfinite(w).all())
        self.assertEqual(score([r],"base")["exact"],0)

if __name__=="__main__":
    unittest.main()
