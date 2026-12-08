import unittest
import torch

from research.v7_counterfactual_fit import smoke, weights_for_pairs

class CounterfactualTest(unittest.TestCase):
    def test_enterpoint(self):
        smoke()
    def test_budget_disagreement_not_called_unjustified(self):
        cf=torch.zeros(3,8)
        cf[1,:3]=torch.tensor([1.,1.4,.15])
        cf[2,:3]=torch.tensor([1.,1.4,.90])
        w=weights_for_pairs(cf,torch.ones(3,dtype=torch.bool),0)
        self.assertEqual(w[1].item(),0.)
        self.assertGreater(w[2].item(),0.)
    def test_never_targets_unchosen_sacrifice(self):
        cf=torch.zeros(2,8)
        cf[0,:3]=torch.tensor([1.,1.,1.])
        self.assertTrue(torch.equal(weights_for_pairs(cf,torch.ones(2,dtype=torch.bool),0),torch.zeros(2)))

if __name__=='__main__': unittest.main()
