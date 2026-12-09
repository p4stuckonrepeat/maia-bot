import unittest
from research.v6_independent.experimental_opponent import corrected,CAP,logit
import torch
class CandidateTests(unittest.TestCase):
    def test_zero_and_mass(self):
        p={"a":.4,"b":.3,"c":.2,"d":.08,"e":.02}
        q=corrected(p,dict(a=0,b=0,c=0,d=0))
        for u in p:self.assertAlmostEqual(q[u],p[u])
        r=corrected(p,dict(a=-100,b=100,c=0,d=0))
        self.assertAlmostEqual(sum(r.values()),1)
        self.assertEqual(r["e"],p["e"])
        self.assertGreater(r["b"],r["a"])
    def test_invalid_support(self):
        with self.assertRaises(ValueError):corrected({"a":1},{"b":0})
    def test_readout(self):
        self.assertAlmostEqual(logit(dict(mean=[0.],scale=[1.],weight=[2.],bias=.5),torch.tensor([1.],dtype=torch.float64)),2.5)
if __name__=="__main__":unittest.main()
