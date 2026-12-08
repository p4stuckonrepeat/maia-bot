import unittest
from unittest.mock import patch

import chess
import torch

from research.v7_counterfactual_features import CounterfactualEngine, shortlist

class CounterfactualFeatureTests(unittest.TestCase):
    def setUp(self):
        self.board=chess.Board()
        for u in ("e2e4","c7c5","g1f3","d7d6","d2d4","c5d4"):
            self.board.push_uci(u)
        self.legal=sorted(m.uci() for m in self.board.legal_moves)
        n=len(self.legal)
        f=torch.zeros((n,7))
        f[8,2]=1.
        f[:2,1]=1.
        self.row=dict(f=f,z=-torch.arange(n,dtype=torch.float32),y=n-1)

    def test_shortlist_does_not_inject_historical_move(self):
        with patch("research.v7_counterfactual_features.phase",return_value="middlegame"):
            a=shortlist(self.board,self.legal,self.row)
            b=shortlist(self.board,self.legal,dict(self.row,y=8,actual_reply="d7d5"))
        self.assertEqual(a,b)
        self.assertEqual(a,[0,1,2,8])
        self.assertNotIn(self.row["y"],a)

    def test_no_counterfactual_changes_outside_scope(self):
        e=CounterfactualEngine.__new__(CounterfactualEngine)
        a=e.add(self.board,self.legal,self.row,detail=True)
        self.assertFalse(a["cf_mask"].any())
        self.assertTrue(torch.equal(a["cf"],torch.zeros_like(a["cf"])))
        self.assertFalse(a["cf_observations"])

if __name__=="__main__": unittest.main()
