import unittest

import torch
from torch import nn

from tal.v11_adapter import Residual
from research.v11.train_neural import objective, eligible


class NeuralTests(unittest.TestCase):
    def test_adapter_starts_as_exact_identity_and_only_residual_receives_gradients(self):
        base = nn.Linear(6, 8)
        base.requires_grad_(False)
        adapter = Residual(base)
        x = torch.randn(4, 6)
        self.assertTrue(torch.equal(adapter(x), base(x)))
        adapter(x).square().mean().backward()
        self.assertIsNone(base.weight.grad)
        self.assertIsNotNone(adapter.b.weight.grad)
        with torch.no_grad():
            adapter.b.weight.fill_(1)
        self.assertFalse(torch.equal(adapter(x), base(x)))
        adapter.enabled = False
        self.assertTrue(torch.equal(adapter(x), base(x)))

    def test_sequence_loss_and_gradient_remain_finite_with_illegal_logits(self):
        legal = torch.tensor([[True, True, False]]*6)
        z = torch.randn(6, 3, requires_grad=True)
        logits = z.masked_fill(~legal, -torch.inf)
        teacher = torch.randn(6, 3).masked_fill(~legal, -torch.inf)
        wdl = torch.randn(6, 3, requires_grad=True)
        loss = objective(logits, wdl, teacher, torch.zeros(6, 3), torch.tensor([0, 1, 0, 1, 0, 1]), legal)
        self.assertTrue(torch.isfinite(loss))
        loss.backward()
        self.assertTrue(torch.isfinite(z.grad).all())
        self.assertTrue(torch.isfinite(wdl.grad).all())

    def test_better_nll_alone_does_not_pass_sequence_gate(self):
        baseline = {'nll': 1., 'exact': 4, 'sequences': {'3': {'exact': 2}, '5': {'exact': 1}},
                    'by_phase': {'middle': {'positions': 10, 'exact': 4}}}
        worse = {'nll': .8, 'exact': 5, 'sequences': {'3': {'exact': 1}, '5': {'exact': 1}},
                 'by_phase': {'middle': {'positions': 10, 'exact': 5}}}
        self.assertFalse(eligible(worse, baseline))


if __name__ == '__main__':
    unittest.main()
