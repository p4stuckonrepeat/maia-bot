import unittest
import torch
from tal.history_v24 import HistoryAdapter, game_groups, sequence_loss

class HistoryTests(unittest.TestCase):
    def test_no_current_or_future_target_leak(self):
        torch.manual_seed(2)
        model=HistoryAdapter(5,8)
        torch.nn.init.normal_(model.output.weight)
        z=torch.randn(5,5)
        m=torch.ones_like(z,dtype=torch.bool)
        y=torch.tensor([0,1,2,3,4])
        changed=y.clone()
        changed[2:]=0
        self.assertTrue(torch.allclose(model(z,m,y)[:3],model(z,m,changed)[:3]))
    def test_mask_and_zero_residual(self):
        model=HistoryAdapter(4,8)
        z=torch.randn(3,4)
        m=torch.tensor([[True,False,True,True]]*3)
        y=torch.tensor([0,2,3])
        out=model(z,m,y)
        self.assertTrue(torch.equal(out[m],z[m]))
        self.assertTrue(torch.isneginf(out[~m]).all())
        loss=sequence_loss(out,y,torch.ones(3,dtype=torch.bool))
        loss.backward()
        self.assertTrue(torch.isfinite(model.output.weight.grad).all())
    def test_reset_and_contiguity(self):
        self.assertEqual(game_groups([(2,1),(2,3),(4,0),(4,2)]),[[0,1],[2,3]])
        with self.assertRaises(ValueError):
            game_groups([(2,1),(2,5)])
    def test_excluded_sequence(self):
        z=torch.randn(3,4)
        y=torch.tensor([0,1,2])
        self.assertEqual(float(sequence_loss(z,y,torch.tensor([True,False,True]))),0)
if __name__=="__main__":
    unittest.main()
