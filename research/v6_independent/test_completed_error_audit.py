import unittest
from research.v6_independent.completed_error_audit import summary,score

class TestCompletedErrorAudit(unittest.TestCase):
    def test_bounds_excluded(self):
        rows=[{"game":1,"regret":[150,300]},{"game":1,"regret":[None,500]},
              {"game":2,"regret":[100,500]}]
        r=summary(rows)
        self.assertEqual(r["positions"],3)
        self.assertEqual(r["games"],2)
        self.assertEqual(r["unbounded_both"],2)
        self.assertEqual(r["stable_150cp"],1)
        self.assertEqual(r["stable_300cp"],0)
    def test_unknown(self):
        self.assertIsNone(summary([{"game":1,"regret":[None,None]}])["mean_high_budget_regret"])
        self.assertIsNone(score({"lowerbound":True},True))

if __name__=="__main__":
    unittest.main()
