import unittest
from tal.paired_audit_v23 import paired_interval

class PairedAuditTests(unittest.TestCase):
    def test_identical(self):
        r=paired_interval([0,0,1],[1,0,1],[1,0,1],repeats=100)
        self.assertEqual(r["delta"],0)
        self.assertEqual(r["ci95"],[0,0])
        self.assertEqual(r["games"],2)
    def test_constant_improvement(self):
        r=paired_interval([0,1,1],[1,1,1],[0,0,0],repeats=100)
        self.assertEqual(r["delta"],1)
        self.assertEqual(r["ci95"],[1,1])
    def test_weighted_point(self):
        r=paired_interval([0,0,1],[1,1,0],[0,0,1],repeats=100)
        self.assertAlmostEqual(r["delta"],1/3)
    def test_invalid(self):
        with self.assertRaises(ValueError):
            paired_interval([],[],[])
if __name__=="__main__":
    unittest.main()
