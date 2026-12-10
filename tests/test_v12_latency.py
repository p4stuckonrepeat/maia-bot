import json,time,unittest
from pathlib import Path
from unittest.mock import patch
import chess
from fastapi.testclient import TestClient
from tal.v12_api import create_app
from tests.test_v11_api import Policy
from tal.v11_tactics import pushed,ProofBudget

class LatencyTests(unittest.TestCase):
 def client(self):
  p=Policy();return p,TestClient(create_app(p,'latency-test-key-123456'))
 def post(self,c,fen,mode='rapid'):
  return c.post('/analyze',headers={'X-API-Key':'latency-test-key-123456'},json={'fen':fen,'mode':mode})
 def test_rook_attack_skips_all_neural_work(self):
  p,c=self.client();r=self.post(c,'1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30');self.assertEqual(r.status_code,200)
  d=r.json();self.assertEqual(d['uci'],'h6h8');self.assertEqual(p.calls,[]);self.assertEqual(d['search']['inference_calls'],0)
 def test_every_saved_fast_proof_is_complete(self):
  p,c=self.client();count=0
  for line in Path('research/v12/policy-v1/attack-screen.jsonl').read_text().splitlines():
   row=json.loads(line);d=self.post(c,row['fen']).json()
   if d['source']!='TAL12_PROVEN_MATE_FAST':continue
   b=chess.Board(row['fen']);proof=d['search']['proof'];child=pushed(b,chess.Move.from_uci(proof['first']));branches=proof['defenses']
   if branches:
    self.assertFalse(child.can_claim_draw());self.assertEqual({x['opponent'] for x in branches},{m.uci() for m in child.legal_moves})
    for x in branches:self.assertTrue(pushed(pushed(child,chess.Move.from_uci(x['opponent'])),chess.Move.from_uci(x['mate'])).is_checkmate())
   else:self.assertTrue(child.is_checkmate())
   count+=1
  self.assertGreater(count,0)
 def test_bullet_never_uses_preflight(self):
  p,c=self.client()
  with patch('tal.v11_tactics.forced_mate_two',side_effect=AssertionError('bullet changed')):
   self.post(c,'1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30','bullet')
  self.assertEqual(len(p.calls),1)
 def test_incomplete_proof_preserves_policy(self):
  p,c=self.client();fen='1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30'
  with patch('tal.v11_tactics.forced_mate_two',side_effect=ProofBudget):d=self.post(c,fen).json()
  self.assertEqual(d['uci'],sorted(m.uci() for m in chess.Board(fen).legal_moves)[0]);self.assertEqual(len(p.calls),1);self.assertIn('policy_ms',d['search'])
 def test_claimable_draw_is_not_a_proved_win(self):
  p,c=self.client();d=self.post(c,'k7/8/2K5/8/8/8/8/5Q2 w - - 100 51').json()
  self.assertNotEqual(d['source'],'TAL12_PROVEN_MATE_FAST')
