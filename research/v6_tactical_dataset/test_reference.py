"""Structural determinism, score coverage, and fixture leak guards."""
import json
from pathlib import Path
import tempfile
import unittest
import chess
from research.v6_tactical_dataset.reference import replay,score_row,freeze,digest

class Policy:
    book=False
    style=True
    mode='review'
    def raw_probs(self,b):
        u=sorted(m.uci() for m in b.legal_moves)
        return dict.fromkeys(u,1/len(u))
    def weights(self,b):
        u=sorted(m.uci() for m in b.legal_moves)
        return {x:(.125 if i<8 else 0) for i,x in enumerate(u)}
    def __call__(self,b):
        return min(m.uci() for m in b.legal_moves)
    def in_book(self,b): return True

def fixture():
    b=chess.Board()
    b.push_uci('e2e4')
    return {'id':'a','game_id':'g','split':'dev','history':['e2e4'],'ply':1,'side':'black','fen':b.fen(),
            'actual':'e7e5','alternatives':[{'move':'e7e5'},{'move':'a7a5'}],
            'motifs':{'oracle':'not passed'},'observed':{'future':'not passed'}}

class ReferenceChecks(unittest.TestCase):
    def test_exact_alignment(self):
        r=score_row(fixture(),Policy())
        self.assertEqual(r['legal'],sorted(r['legal']))
        self.assertEqual(r['raw_pick'],'a7a5')
        self.assertEqual(r['weighted_pick'],'a7a5')
        self.assertTrue(r['in_book'])
        self.assertNotIn('motifs',r)
        self.assertFalse(r['alternatives'][0]['shortlisted'])
        self.assertIsNone(r['alternatives'][0]['style_rank'])
        self.assertTrue(r['alternatives'][1]['shortlisted'])

    def test_rejects_bad_fixture(self):
        for change in ({'ply':2},{'side':'white'},{'fen':chess.STARTING_FEN},
                       {'split':'reserve'},{'alternatives':[{'move':'e7e5'},{'move':'a1a8'}]},
                       {'alternatives':[{'move':'e7e5'},{'move':'e7e5'}]}):
            with self.assertRaises(ValueError): replay(fixture()|change)

    def test_refuses_overwrite_and_locks_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fixture.jsonl';o=Path(d)/'reference.jsonl'
            p.write_text(json.dumps(fixture())+'\n')
            m=freeze(p,o,Policy(),{})
            self.assertEqual(m['positions'],1)
            self.assertEqual(m['reference_sha256'],digest(o))
            self.assertEqual(m,json.loads(o.with_suffix('.manifest.json').read_text()))
            with self.assertRaises(FileExistsError): freeze(p,o,Policy(),{})
