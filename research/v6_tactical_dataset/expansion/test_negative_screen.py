"""The widened heuristic may authorize exact rechecking, not adjudication."""
import unittest
from research.v6_tactical_dataset.expansion.negative_screen import exact_offers, prospective

class WideScreen(unittest.TestCase):
    def test_exact_only_admission(self):
        row={'qualifying_moves':[{'move':'x'}]}
        self.assertTrue(prospective(row,{'x':.008},[str(i) for i in range(11)]+['x']))
        self.assertEqual(exact_offers(row,{'x':.0099},['x']),[])
        self.assertEqual(exact_offers(row,{'x':.3},['a','b','c','d','e','f','g','h']),[])
        self.assertEqual(exact_offers(row,{'x':.01},['x'])[0]['raw_rank'],1)
        self.assertFalse(prospective(row,{'x':.00799},['x']))
