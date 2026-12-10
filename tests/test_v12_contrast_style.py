import unittest,math
import chess
from research.v12.contrast_style import apply
from tal.v10_style import FEATURES
class ContrastTests(unittest.TestCase):
 def setUp(self):
  self.b=chess.Board();self.p={m.uci():1/self.b.legal_moves.count() for m in self.b.legal_moves};self.w=[.5]*len(FEATURES)
 def test_bullet_unchanged(self):self.assertEqual(apply(self.b,self.p,self.w,'bullet'),self.p)
 def test_proved_win_unchanged(self):
  p={u:float(u=='e2e4') for u in self.p};self.assertEqual(apply(self.b,p,self.w),p)
 def test_zero_weights_are_identity(self):self.assertEqual(apply(self.b,self.p,[0.]*len(FEATURES)),self.p)
 def test_policy_is_legal_normalized_and_ratio_bounded(self):
  q=apply(self.b,self.p,self.w);self.assertEqual(set(q),set(self.p));self.assertAlmostEqual(sum(q.values()),1)
  for u in q:
   for v in q:self.assertLessEqual(q[u]/q[v]/(self.p[u]/self.p[v]),math.exp(.3)+1e-10)
 def test_caller_history_is_unchanged(self):
  b=self.b;b.push_san('e4');b.push_san('e5');p={m.uci():1/b.legal_moves.count() for m in b.legal_moves};old=b.fen(),list(b.move_stack);apply(b,p,self.w);self.assertEqual((b.fen(),b.move_stack),old)
 def test_invalid_inputs_rejected(self):
  for p,w in [({'a1a8':1.},self.w),(self.p,[float('nan')]*len(FEATURES)),(self.p,[])]:
   with self.assertRaises(ValueError):apply(self.b,p,w)
