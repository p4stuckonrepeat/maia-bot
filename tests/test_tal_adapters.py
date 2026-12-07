import unittest
import torch
from tal.adapters_v23 import Adapter, triples

class AdapterTests(unittest.TestCase):
    def test_initial_policy_preserved_and_masked(self):
        for conditioned in (False,True):
            model=Adapter(4,rank=2,conditioned=conditioned)
            z=torch.tensor([[1.,2.,3.,4.],[4.,3.,2.,1.]])
            legal=torch.tensor([[True,False,True,True],[False,True,True,True]])
            e=torch.tensor([0,4])
            out=model(z,legal,e)
            self.assertTrue(torch.equal(out[legal],z[legal]))
            self.assertTrue(torch.isneginf(out[~legal]).all())
            torch.nn.functional.cross_entropy(out,torch.tensor([2,1])).backward()
            self.assertTrue(torch.isfinite(model.up.weight.grad).all())
    def test_triples_do_not_cross_games(self):
        self.assertEqual(triples([(0,2),(0,4),(1,6),(0,6)]).tolist(),[[0,1,3]])
        self.assertEqual(tuple(triples([(0,2),(1,4)]).shape),(0,3))
if __name__=="__main__":
    unittest.main()
