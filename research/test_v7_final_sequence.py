import unittest
import tempfile
from pathlib import Path
import torch

from chessds_dsc.model import DSCConfig, DSCModel
from research.v7_final_sequence import FinalSequence, targets, train, load_candidate, MODEL_SHA

class SequenceTest(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(1);torch.manual_seed(734)
        self.m=DSCModel(DSCConfig(width=32,n_layers=1,gab_compress=4,gab_hidden=16,gab_head_dim=8)).eval().requires_grad_(False)
        self.a=FinalSequence(32)
        self.h=torch.randn(10,64,32)
        self.idx=torch.tensor([[12544,12545,12546,12547,8191,0]]*10)
        self.legal=torch.tensor([[1,1,1,1,1,0]]*10,dtype=torch.bool)
    def test_exact_native_and_frozen_grad(self):
        with torch.no_grad():
            native=self.m.policy(self.m.ln_f(self.m.blocks[-1](self.h,self.m.gab_shared))).gather(1,self.idx).masked_fill(~self.legal,float('-inf'))
        self.assertTrue(torch.equal(self.a(self.m,self.h,self.idx,self.legal),native))
        y=torch.arange(10)%5
        logs=train(self.m,self.a,(self.h,self.idx,self.legal,native,y),'sequence',851,1)
        self.assertGreater(logs[0]['extra_norm'],0)
        self.assertFalse(torch.equal(self.a(self.m,self.h,self.idx,self.legal),native))
        self.assertTrue(all(p.grad is None for p in self.m.parameters()))
    def test_exact_checkpoint_reload(self):
        from safetensors.torch import save_file
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'state.safetensors'
            save_file(self.a.state_dict(),f,metadata={'base_sha256':MODEL_SHA,'mode':'sequence'})
            q=load_candidate(f,self.m)
            self.assertTrue(torch.equal(q(self.m,self.h,self.idx,self.legal),self.a(self.m,self.h,self.idx,self.legal)))
    def test_history_gate_ignores_future(self):
        with torch.no_grad(): self.a.ctx[-1].weight.copy_(torch.randn_like(self.a.ctx[-1].weight))
        u=self.a.gates(self.h,self.m.blocks[-1].ln1)
        modified=self.h.clone(); modified[3:]+=torch.randn_like(modified[3:])
        v=self.a.gates(modified,self.m.blocks[-1].ln1)
        self.assertTrue(torch.equal(u[:3],v[:3]))
    def test_sequence_loss_couples_order_not_nll(self):
        s=torch.tensor([[3.,0.],[3.,0.],[-3.,0.],[-3.,0.],[3.,0.]]); y=torch.zeros(5,dtype=torch.long)
        m=torch.ones_like(s,dtype=torch.bool)
        c0,b0,*_=targets(s,y,m)
        c1,b1,*_=targets(s[[0,2,1,4,3]],y,m)
        self.assertAlmostEqual(float(c0),float(c1),places=6)
        self.assertNotEqual(float(b0),float(b1))

if __name__=='__main__': unittest.main()
