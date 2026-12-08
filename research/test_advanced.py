"""Synthetic research regression tests. No checkpoint, external PGN or engine needed."""
import unittest
import random
import chess
import torch

from research.autonomous_games import describe_move, opponent_profile, choose, play
from research.plan_multitask import context_for, plans, PlanNet, HORIZONS, PLAN_KEYS
from research.novelty_audit import position_key

class Flat:
    def scores(self,b):
        return {m.uci():0. for m in b.legal_moves}

class AdvancedTests(unittest.TestCase):
    def test_features_do_not_mutate_history(self):
        b=chess.Board()
        b.push_san("e4");b.push_san("e5")
        before=(b.fen(),list(b.move_stack))
        describe_move(b,b.parse_san("Nf3"))
        tokens,n,profile=context_for(b,b.turn)
        self.assertEqual(n,2)
        self.assertEqual(tokens.shape[0],2)
        self.assertEqual(opponent_profile(b,b.turn)["observations"],1)
        self.assertEqual(before,(b.fen(),list(b.move_stack)))

    def test_incomplete_plan_mask(self):
        b=chess.Board()
        y,mask=plans(b,[b.parse_san("e4")],b.turn)
        self.assertEqual(tuple(y.shape),(len(HORIZONS),len(PLAN_KEYS)))
        self.assertFalse(mask.any())
        self.assertEqual(len(b.move_stack),0)

    def test_zero_initial_residual_and_causal_inputs(self):
        x=torch.randn(4,12);z=torch.randn(4);tokens=torch.randn(3,8)
        row=(x,z,tokens,3,torch.zeros(7),torch.randn(3),1,0,torch.zeros(3,4),torch.zeros(3,dtype=torch.bool))
        net=PlanNet(12,8)
        logits,value,_=net(row)
        torch.testing.assert_close(logits,z)
        torch.testing.assert_close(value,row[5])
        # Training labels are not part of the forward inputs.
        logits2,value2,_=net(row[:6]+(3,2,torch.ones(3,4),torch.ones(3,dtype=torch.bool)))
        torch.testing.assert_close(logits2,logits)
        torch.testing.assert_close(value2,value)

    def test_seeded_simulation_and_cap(self):
        a,ar=play(Flat(),Flat(),"reference",chess.WHITE,42,4,0)
        b,br=play(Flat(),Flat(),"reference",chess.WHITE,42,4,0)
        self.assertEqual(list(a.mainline_moves()),list(b.mainline_moves()))
        self.assertEqual(ar["result"],"*")
        self.assertEqual(ar["termination"],"ply_cap_unfinished")
        self.assertEqual(ar["plies"],4)

    def test_transposition_key(self):
        a=chess.Board();b=chess.Board()
        for san in ("Nf3","Nf6","Nc3","Nc6"):
            a.push_san(san)
        for san in ("Nc3","Nc6","Nf3","Nf6"):
            b.push_san(san)
        self.assertEqual(position_key(a),position_key(b))
if __name__=="__main__":
    unittest.main()
