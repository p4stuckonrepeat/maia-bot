import unittest
from types import SimpleNamespace
import chess
from research.v6_independent.long_horizon import ContinuationPolicy,corrected,value,ranked

class Fake(ContinuationPolicy):
    def __init__(self,horizon):
        super().__init__(None,horizon)
        self.depths=[]
    def predict(self,boards):
        self.depths.extend(len(b.move_stack) for b in boards)
        out=[]
        for b in boards:
            if b.is_game_over(claim_draw=True):out.append(None);continue
            legal=sorted(m.uci() for m in b.legal_moves)
            p={u:1/len(legal) for u in legal}
            out.append(SimpleNamespace(moves=p,wdl=SimpleNamespace(win=.3,draw=.4,loss=.3)))
        return out

class TestHorizon(unittest.TestCase):
    def test_perspective(self):
        b=chess.Board();p=SimpleNamespace(wdl=SimpleNamespace(win=.7,draw=.2,loss=.1))
        self.assertAlmostEqual(value(b,True,p),.8)
        self.assertAlmostEqual(value(b,False,p),.2)
    def test_terminal(self):
        b=chess.Board()
        for u in ("f2f3","e7e5","g2g4","d8h4"):b.push_uci(u)
        self.assertEqual(value(b,True,None),0.)
        self.assertEqual(value(b,False,None),1.)
    def test_rollout_depth_and_history(self):
        b=chess.Board();original=b.fen()
        for horizon in (2,6):
            p=Fake(horizon);w=p.weights(b)
            self.assertEqual(max(p.depths),horizon)
            self.assertEqual(set(w),{m.uci() for m in b.legal_moves})
            self.assertAlmostEqual(sum(w.values()),1.)
            self.assertEqual(b.fen(),original)
            self.assertEqual(len(b.move_stack),0)
            self.assertEqual(p(b),p(b))
    def test_bounded_correction(self):
        p={"a":.4,"b":.3,"c":.2,"d":.1}
        q=corrected(p,{"a":.5,"b":.5,"c":.5})
        for u in p:self.assertAlmostEqual(p[u],q[u])
        r=corrected(p,{"a":0.,"b":1.,"c":.5})
        self.assertEqual(r["d"],p["d"])
        self.assertAlmostEqual(sum(r.values()),1.)
        self.assertGreater(r["b"],r["a"])
    def test_float32_boundary(self):
        p={"a":.4,"b":.3,"c":.2,"d":.1}
        a=corrected(p,{"a":1+1e-7,"b":-1e-7,"c":.5})
        b=corrected(p,{"a":1.,"b":0.,"c":.5})
        self.assertEqual(a,b)
        with self.assertRaises(ValueError):corrected(p,{"a":1.001,"b":0.,"c":.5})
        with self.assertRaises(ValueError):corrected(p,{"a":float("nan"),"b":0.,"c":.5})
        with self.assertRaises(ValueError):corrected(p,{"a":1.,"b":0.,"d":.5})
if __name__=="__main__":unittest.main()
