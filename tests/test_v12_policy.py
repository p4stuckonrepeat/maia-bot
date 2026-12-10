import unittest
import chess
from tal.v11_tactics import guard,pushed
from tal.v12_policy import forcing_repair,Tal12
from tests.test_v10_policy import Neutral

class PolicyTests(unittest.TestCase):
 def test_archival_rook_sacrifice_answers_every_defense(self):
  b=chess.Board('1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30')
  p={m.uci():0. for m in b.legal_moves};p.update(h6h7=.9,h6h8=.1)
  q,e=forcing_repair(b,p,seconds=1)
  self.assertEqual(q['h6h8'],1.)
  child=pushed(b,chess.Move.from_uci('h6h8'));proof=e['proven_wins']['h6h8']
  self.assertEqual({x['opponent'] for x in proof},{m.uci() for m in child.legal_moves})
  for x in proof:self.assertTrue(pushed(pushed(child,chess.Move.from_uci(x['opponent'])),chess.Move.from_uci(x['mate'])).is_checkmate())
 def test_finds_proved_attack_outside_old_top_four(self):
  b=chess.Board('k7/8/2K5/8/8/8/8/5Q2 w - - 0 1')
  p={m.uci():0. for m in b.legal_moves};p.update(f1e2=.3,f1f2=.25,f1g1=.2,f1h1=.15,f1a6=.1)
  old,_=guard(b,p,'rapid')
  self.assertEqual(min(old,key=lambda u:(-old[u],u)),'f1e2')
  q,e=forcing_repair(b,old,seconds=1)
  self.assertEqual(q['f1a6'],1);self.assertTrue(e['changed_move'])
  child=pushed(b,chess.Move.from_uci('f1a6'));proof=e['proven_wins']['f1a6']
  self.assertEqual({r['opponent'] for r in proof},{m.uci() for m in child.legal_moves})
  for r in proof:self.assertTrue(pushed(pushed(child,chess.Move.from_uci(r['opponent'])),chess.Move.from_uci(r['mate'])).is_checkmate())
 def test_ordinary_preferences_preserved_exactly(self):
  b=chess.Board();p={m.uci():1/b.legal_moves.count() for m in b.legal_moves}
  q,e=forcing_repair(b,p,seconds=1);self.assertEqual(q,p);self.assertFalse(e['changed_move'])
 def test_interruption_never_fabricates_win(self):
  b=chess.Board('k7/8/2K5/8/8/8/8/5Q2 w - - 0 1');p={m.uci():1/b.legal_moves.count() for m in b.legal_moves}
  q,e=forcing_repair(b,p,nodes=0,seconds=1);self.assertEqual(q,p);self.assertFalse(e['proven_wins'])
 def test_draw_claim_is_a_defense_and_input_is_unchanged(self):
  b=chess.Board('k7/8/2K5/8/8/8/8/5Q2 w - - 100 51');p={m.uci():1/b.legal_moves.count() for m in b.legal_moves};old=b.fen(),list(b.move_stack)
  q,e=forcing_repair(b,p,seconds=1);self.assertEqual(q,p);self.assertFalse(e['proven_wins']);self.assertEqual((b.fen(),b.move_stack),old)
 def test_repair_adds_no_neural_calls_and_bullet_distribution_is_unchanged(self):
  from tal.v11_policy import TalSearch11
  from tal.v12_policy import TalSearch12
  from research.v6_independent.test_long_horizon import Fake
  class Old(TalSearch11):
   def predict(self,boards):return Fake.predict(self,boards)
  class New(TalSearch12):
   def predict(self,boards):return Fake.predict(self,boards)
  for mode in ('bullet','rapid'):
   old=Old(None,Neutral(),mode);new=New(None,Neutral(),mode)
   old.depths=[];new.depths=[]
   before=old.weights(chess.Board());after=new.weights(chess.Board())
   self.assertEqual(before,after);self.assertEqual(old.last_boards,new.last_boards)
   self.assertEqual(old.last_depth,new.last_depth)
 def test_book_and_forced_paths_do_not_need_model(self):
  p=Tal12(None,Neutral());b=chess.Board();self.assertIn(chess.Move.from_uci(p.select(b)),b.legal_moves)
