import unittest,asyncio,time,threading
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import chess
from fastapi.testclient import TestClient
from tal.v13_api import VERSION, create_app
from tal.v13_cancel import DisconnectCancellation
from tal.v13_policy import TalSearch13
from tal.v10_policy import BudgetReached,history_key
from tests.test_v11_api import Policy,APITests
FEN='1r3k2/2n1p1b1/p2p2QR/2pq1pN1/bp6/7P/2P2PP1/4RBK1 w - - 0 30'
KEY={'X-API-Key':'long-test-key-123456'}
class V13Contract(APITests):
 def setUp(self):
  p=patch('tests.test_v11_api.create_app',create_app);p.start();self.addCleanup(p.stop);super().setUp()
 def test_auth_cors_and_health(self):
  origin={'Origin':'https://www.chess.com'}
  r=self.client.get('/analyze',params={'fen':chess.STARTING_FEN},headers=origin);self.assertEqual(r.status_code,401);self.assertEqual(r.headers['access-control-allow-origin'],origin['Origin'])
  r=self.client.options('/analyze',headers={**origin,'Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'content-type,x-api-key'});self.assertEqual(r.status_code,200)
  r=self.client.get('/analyze',params={'fen':chess.STARTING_FEN},headers={'Authorization':'Bearer '+self.headers['X-API-Key']});self.assertEqual(r.status_code,200)
  health=self.client.get('/health').json();self.assertEqual(health['api_version'],VERSION);self.assertEqual(set(health['modes']),{'bullet','blitz','rapid','classical'})
class RuntimeTests(unittest.TestCase):
 def test_cancel_before_forward(self):
  p=TalSearch13(None,mode='blitz');p.cancel_check=lambda:True
  with self.assertRaises(BudgetReached):p.predict([chess.Board()])
 def test_exact_cached_answer_skips_policy(self):
  p=Policy();b=chess.Board(FEN);u=next(iter(b.legal_moves)).uci();p.cache={('bullet',history_key(b),None):(u,'CACHED',{'depth':2},.3)}
  c=TestClient(create_app(p,KEY['X-API-Key']));r=c.post('/analyze',headers=KEY,json={'fen':FEN,'mode':'bullet','clock':{'remaining_ms':1,'increment_ms':0}})
  self.assertEqual(r.status_code,200);self.assertEqual(r.json()['uci'],u);self.assertTrue(r.json()['search']['cache_hit']);self.assertEqual(p.calls,[])
 def test_busy_clocked_request_never_invents_move(self):
  entered=threading.Event();release=threading.Event()
  class Slow(Policy):
   def select(self,b,mode,seed):entered.set();release.wait(3);return super().select(b,mode,seed)
  c=TestClient(create_app(Slow(),KEY['X-API-Key']))
  with ThreadPoolExecutor(2) as pool:
   first=pool.submit(lambda:c.post('/analyze',headers=KEY,json={'fen':FEN,'mode':'bullet'}));self.assertTrue(entered.wait(2))
   try:
    r=c.post('/analyze',headers=KEY,json={'fen':FEN,'mode':'bullet','clock':{'remaining_ms':1,'increment_ms':0}})
    self.assertEqual(r.status_code,503);self.assertNotIn('uci',r.json())
   finally:release.set();self.assertEqual(first.result().status_code,200)
 def test_disconnect_observed_after_complete_body(self):
  async def scenario():
   q=asyncio.Queue();await q.put({'type':'http.request','body':b'{}','more_body':False});seen=[]
   async def app(scope,receive,send):
    seen.append((await receive())['body']);await q.put({'type':'http.disconnect'})
    for _ in range(50):
     if scope['tal_cancel'].is_set():seen.append('cancelled');return
     await asyncio.sleep(.002)
    raise AssertionError('disconnect not observed')
   async def send(message):pass
   await DisconnectCancellation(app)({'type':'http','path':'/analyze'},q.get,send)
   self.assertEqual(seen,[b'{}','cancelled'])
  asyncio.run(scenario())

 def test_cancel_after_inflight_call_prevents_more_forwards(self):
  from tal.v12_policy import TalSearch12
  cancelled=threading.Event();calls=[];p=TalSearch13(None,mode='blitz');p.cancel_check=cancelled.is_set
  def forward(boards):calls.append(boards);cancelled.set();return [None]
  with patch.object(TalSearch12,'predict',side_effect=forward):
   with self.assertRaises(BudgetReached):p.predict([chess.Board()])
   with self.assertRaises(BudgetReached):p.predict([chess.Board()])
  self.assertEqual(len(calls),1)

 def test_blitz_clock_emergency_does_not_return_alphabetical_move(self):
  from tal.v13_policy import Tal13
  p=Tal13(None)
  with self.assertRaises(BudgetReached):p.select_clocked(chess.Board(FEN),'blitz',None,{'remaining_ms':1,'increment_ms':0})

 def test_candidate_metadata_preserves_distribution_and_search_work(self):
  from tal.v12_policy import TalSearch12
  from research.v6_independent.test_long_horizon import Fake
  from tests.test_v10_policy import Neutral
  class Old(TalSearch12):
   def predict(self,b):return Fake.predict(self,b)
  class New(TalSearch13):
   def predict(self,b):return Fake.predict(self,b)
  old=Old(None,Neutral(),'bullet');new=New(None,Neutral(),'bullet');old.depths=[];new.depths=[]
  p=old.weights(chess.Board());q=new.weights(chess.Board());self.assertEqual(set(p),set(q));self.assertAlmostEqual(sum(q.values()),1.);self.assertEqual(old.last_boards,new.last_boards)
  self.assertEqual([x['uci'] for x in new.last_stats['candidates']],sorted(q,key=lambda u:(-q[u],u))[:3])

 def test_continuations_are_legal_paths_under_chosen_root(self):
  from tal.v12_policy import TalSearch12
  from research.v6_independent.test_long_horizon import Fake
  from tests.test_v10_policy import Neutral
  p=TalSearch13(None,Neutral(),'rapid');p.depths=[];board=chess.Board()
  with patch.object(TalSearch12,'predict',Fake.predict):weights=p.weights(board)
  chosen=min(weights,key=lambda u:(-weights[u],u));plans=p.last_stats['continuations'];self.assertTrue(plans)
  for plan in plans:
   self.assertEqual(plan['after_move'],chosen);b=board.copy();b.push_uci(chosen);b.push_uci(plan['opponent']);self.assertEqual(b.fen(),plan['fen']);self.assertIn(chess.Move.from_uci(plan['reply']),b.legal_moves)
