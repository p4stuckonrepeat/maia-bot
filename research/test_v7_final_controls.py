import unittest

import chess
import torch

from research.v7_final_mechanistic import patch_squares, compare_scores
from research.v7_final_pool import Pool, fit

class FinalControlTests(unittest.TestCase):
    def test_equal_cardinality_spatial_negative_control(self):
        for board in (chess.Board(),chess.Board().mirror()):
            a,b=(patch_squares(board,n) for n in ("ring","far"))
            self.assertEqual(len(a),len(b))
            self.assertFalse(set(a)&set(b))
            self.assertTrue(all(0<=x<64 for x in a+b))

    def test_native_probability_distance_identity(self):
        pred=type("Prediction",(),{"moves":{"e2e4":.6,"d2d4":.4}})()
        self.assertEqual(compare_scores(pred,pred,["d2d4","e2e4"],1),[0.]*4)

    def test_calibration_rank_preservation_and_majority_guard(self):
        torch.set_num_threads(1)
        l=torch.log_softmax(torch.tensor([[[2.,1.,0.],[0.,1.,2.]],[[3.,1.,2.],[1.,2.,3.]]],
                          dtype=torch.float64),dim=2)
        x=torch.tensor([[0.,1.],[1.,0.]],dtype=torch.float64)
        y=torch.tensor([0,2])
        arms,_,_=fit(l,y,x)
        mod=Pool("temperature",2,2)
        mod.load_state_dict({k:torch.tensor(y,dtype=torch.float64) for k,y in arms["temperature"]["state"].items()})
        self.assertTrue(torch.equal(mod(l,x).argmax(1),l[:,0].argmax(1)))
        for n in ("global_pool","gated_pool"):
            model=Pool(n,2,2)
            model.load_state_dict({k:torch.tensor(q,dtype=torch.float64) for k,q in arms[n]["state"].items()})
            w=model.alpha(x)
            self.assertTrue(torch.all((w>=0)&(w<=.45)))
            self.assertTrue(torch.allclose(model(l,x).exp().sum(1),torch.ones(2,dtype=torch.float64)))

if __name__=="__main__":unittest.main()
