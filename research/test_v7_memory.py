"""Synthetic unit tests for historical memory, independent of model weights."""
import unittest
import torch
from research.v7_historical_memory import HistoricalMemory, Correction, augment

def row(phase=0,choice=0,game=0):
    x=torch.zeros(8);x[phase]=1.
    f=torch.zeros(2,7);f[1,0]=1.
    return {"ctx":x,"f":f,"y":choice,"mask":torch.tensor([True,False,False,False,False,False,False]),
            "z":torch.zeros(2),"game":game}

class MemoryTests(unittest.TestCase):
    def test_rates_and_mask(self):
        mem=HistoricalMemory([[row(0,1,i)] for i in range(16)],k=16,shrink=4.)
        query=row(0,0,20)
        rates,support=mem.rates(query)
        self.assertAlmostEqual(float(rates[0]),1.)
        self.assertTrue(torch.equal(support[1:],torch.zeros(6)))
        corr=mem.correction(query,1.)
        self.assertEqual(float(corr[0]),0.)
        self.assertGreater(float(corr[1]),0.)
    def test_phase_and_no_target_dependency(self):
        mem=HistoricalMemory([[row(0,1,i)] for i in range(16)]+[[row(1,0,i+16)] for i in range(16)],k=16,shrink=4.)
        q=row(0,0,40);r=row(1,1,41)
        self.assertGreater(float(mem.rates(q)[0][0]),float(mem.rates(r)[0][0]))
        before=mem.correction(q,1.)
        q["y"]=1
        self.assertTrue(torch.equal(before,mem.correction(q,1.)))
    def test_imbalanced_phase_keeps_exact_stratum(self):
        mem=HistoricalMemory([[row(0,1,i)] for i in range(15)]+
                             [[row(1,0,i+15)] for i in range(85)],k=64)
        _,support=mem.rates(row(0,0,100))
        self.assertAlmostEqual(float(support[0]),15.)
    def test_zero_strength_preserves_reference(self):
        mem=HistoricalMemory([[row(0,1,0)]])
        a=augment([[row(0,0,20)]],mem)[0][0]
        self.assertTrue(torch.equal(Correction(0.)(a),a["z"]))

if __name__=="__main__":
    unittest.main()
