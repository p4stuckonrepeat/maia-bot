import unittest
import torch

from chessds_dsc.model import DSCConfig, PolicyHead
from research.v7_preference_native import Native, fit

class NativeTest(unittest.TestCase):
    def setUp(self):
        torch.manual_seed(29)
        torch.set_num_threads(1)
        self.r=Native(32,32,rank=4)
        self.p=PolicyHead(DSCConfig(width=32,n_layers=1)).eval().requires_grad_(False)
        self.h=torch.randn(8,64,32)
        # Includes three underpromotion channels and a padded illegal entry.
        self.idx=torch.tensor([[12544,12545,12546,12547,8191,0]]*8)
        self.legal=torch.tensor([[1,1,1,1,1,0]]*8,dtype=torch.bool)
        self.base=self.p(self.h).gather(1,self.idx).masked_fill(~self.legal,float('-inf'))
    def test_exact_native_at_initialization_with_promotion_channels(self):
        self.assertTrue(torch.equal(self.r(self.p,self.h,self.idx,self.legal),self.base))
    def test_actual_fit_moves_scores_and_frozen_projection_stays(self):
        before=self.p.k.weight.detach().clone()
        y=torch.tensor([1]*8)
        fit(self.r,self.p,(self.h,self.idx,self.legal,self.base,self.base,y),adaptive=True,epochs=2)
        out=self.r(self.p,self.h,self.idx,self.legal)
        self.assertFalse(torch.equal(out,self.base))
        self.assertTrue(torch.equal(self.p.k.weight,before))
        self.assertTrue(torch.isneginf(out[~self.legal]).all())
        self.assertTrue(torch.isfinite(out[self.legal]).all())

if __name__=='__main__': unittest.main()
