import unittest
from research.v6_decoding_replication import interval

class TestReplication(unittest.TestCase):
    def test_paired_constant_effect(self):
        rows=[{"game":str(i),"event":str(i//2),"d":.25} for i in range(8)]
        r=interval(rows,lambda x:x["d"],"event",reps=100)
        self.assertEqual(r["ci95"],[.25,.25])
        self.assertEqual(r["clusters"],4)

    def test_position_weighting(self):
        rows=[{"game":"a","d":1.},{"game":"a","d":1.},{"game":"b","d":0.}]
        r=interval(rows,lambda x:x["d"],"game",reps=100)
        self.assertAlmostEqual(r["estimate"],2/3)

if __name__=="__main__":
    unittest.main()
