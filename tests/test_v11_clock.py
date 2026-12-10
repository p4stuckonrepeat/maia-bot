import unittest
from unittest.mock import patch
import chess
from tal.v11_clock import allocate
from tal.v11_policy import Tal11, PROFILES
from tests.test_v11_policy import Search
from tests.test_v10_policy import Neutral
from fastapi.testclient import TestClient
from tal.v11_api import create_app
from tests.test_v11_api import Policy

class ClockTests(unittest.TestCase):
    def test_clock_formula_uses_increment_age_and_late_phase(self):
        b=chess.Board()
        base=allocate(b,{'remaining_ms':600000,'increment_ms':0})
        rich=allocate(b,{'remaining_ms':900000,'increment_ms':10000})
        self.assertGreater(rich['budget_seconds'],base['budget_seconds'])
        self.assertGreater(base['stall_seconds'],10)
        b.fullmove_number=50
        self.assertGreater(allocate(b,{'remaining_ms':600000,'increment_ms':0})['fair_share_seconds'],base['fair_share_seconds'])
        self.assertEqual(allocate(b,{'remaining_ms':10,'increment_ms':0})['budget_seconds'],0)

    def test_book_request_never_enters_policy(self):
        from types import SimpleNamespace
        from bot.book import key
        p=Policy();p.book=SimpleNamespace(data={'white':{key(chess.Board()):{'e2e4':1}},'black':{}})
        client=TestClient(create_app(p,'private-test-key-123456'))
        r=client.post('/analyze',headers={'X-API-Key':'private-test-key-123456'},json={})
        self.assertEqual(r.status_code,200);self.assertEqual(r.json()['source'],'BOOK_TAL_HISTORICAL')
        self.assertEqual(p.calls,[]);self.assertEqual(r.json()['search']['evaluated_boards'],0)

    def test_api_receives_clock_but_does_not_invent_one(self):
        class P(Policy):
            def select_clocked(self,b,mode,seed,clock):
                self.clock=clock;return self.select(b,mode,seed)
        p=P();client=TestClient(create_app(p,'private-test-key-123456'))
        r=client.post('/analyze',headers={'X-API-Key':'private-test-key-123456'},json={'clock':{'remaining_ms':600000,'increment_ms':5000}})
        self.assertEqual(r.status_code,200);self.assertEqual(p.clock['increment_ms'],5000)
        self.assertEqual(client.post('/analyze',headers={'X-API-Key':'private-test-key-123456'},json={'clock':{'remaining_ms':600000}}).status_code,422)

    def test_rapid_reaches_six_ply_with_generous_actual_clock(self):
        class NoBook:
            def pick(self,*_):return None
        p=Tal11(None,Neutral(),NoBook());p.policies={m:Search(m) for m in PROFILES}
        with patch('tal.v10_policy.triggers',return_value=['forcing']):
            p.select_clocked(chess.Board(),'rapid',None,{'remaining_ms':900000,'increment_ms':10000})
        self.assertEqual(p.last_stats['depth'],6)
        self.assertEqual(p.policies['rapid'].profile,PROFILES['rapid'])

    def test_root_forward_overruns_once_then_keeps_its_completed_prior(self):
        s=Search('rapid');s.clock_allocation={}
        from tal.v10_policy import Profile
        s.profile=Profile(6,3,3,256,.1)
        now=[0.];calls=[]
        original=s.predict
        def predict(boards):
            calls.append(len(boards));now[0]+=.2
            return original(boards)
        s.predict=predict
        with patch('tal.v11_policy.time.monotonic',side_effect=lambda:now[0]):
            result=s.weights(chess.Board())
        self.assertEqual(calls,[1]);self.assertEqual(s.last_stats['depth'],0)
        self.assertAlmostEqual(sum(result.values()),1)

    def test_emergency_uses_no_network(self):
        p=Tal11(None,Neutral())
        p.select_clocked(chess.Board(),'rapid',None,{'remaining_ms':1,'increment_ms':0})
        self.assertEqual(p.last_stats['evaluated_boards'],0)
