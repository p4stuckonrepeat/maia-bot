import unittest
import torch
from torch import nn
from torch.nn.utils import parametrize
from tal.dsc79_research import LowRank

class DSCTests(unittest.TestCase):
    def test_adapter_starts_as_identity_and_trains(self):
        layer=nn.Linear(8,12)
        layer.requires_grad_(False)
        x=torch.randn(3,8)
        original=layer(x).detach()
        parametrize.register_parametrization(layer,"weight",LowRank(layer.weight))
        self.assertTrue(torch.equal(original,layer(x)))
        layer(x).sum().backward()
        self.assertFalse(layer.parametrizations.weight.original.requires_grad)
        self.assertTrue(torch.isfinite(layer.parametrizations.weight[0].b.grad).all())

if __name__=="__main__":
    unittest.main()
